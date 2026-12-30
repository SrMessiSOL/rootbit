"""Signed transaction expectations, independent of the compiler's interpreter."""
from pathlib import Path

from rb import ir
from rb.agent_vm import simulate, simulate_batch
from rb.compiler import Compiler
from rb.language import Program, check


def build(source):
    compiler = Compiler(Program(ir.encode(source)))
    image, _ = compiler.build()
    return compiler, image


def replay(label, program, inputs, before, code, after, fee):
    result = simulate(*program, inputs, before)
    check(result["status"] == code and result["accounts"] == after, label)
    check(result["compute_units"] > 0 and result["fee"] == fee, label)
    print(label, result)


def batch(label, program, amounts, before, code, index, after):
    inputs = [{"amount": value} for value in amounts]
    result = simulate_batch(*program, inputs, before)
    check(result["status"] == code and result["failed_index"] == index, label)
    check(result["count"] == len(inputs) and result["accounts"] == after, label)
    check(result["compute_units"] > 0 and result["fee"] == 10000, label)
    check(len(bytes.fromhex(result["transaction_sha256"])) == 32, label)
    print(label, result)
    return result


def invalid(label, program, inputs, before, reason, runner=simulate):
    try:
        runner(*program, inputs, before)
    except ValueError as exc:
        check(reason in str(exc), f"{label}: unexpected error {exc}")
        print(label, str(exc))
        return
    raise AssertionError(f"{label}: invalid request accepted")


def main():
    fees = build(Path("examples/v25/fees.root").read_text())
    initial = {"config": {"fee": 25}}
    replay("fees boundary", fees, {"requested": 10000}, initial,
           0, {"config": {"fee": 10000}}, 5000)
    replay("fees rejected", fees, {"requested": 10001}, initial,
           13, {"config": {"fee": 25}}, 5000)

    counter = build(Path("rb/templates/counter.root").read_text())
    state = {"state": {"value": 7}}
    replay("signed counter", counter, {"amount": 2}, state,
           0, {"state": {"value": 9}}, 10000)
    replay("zero amount", counter, {"amount": 0}, state,
           13, {"state": {"value": 7}}, 10000)

    move = build(Path("examples/v24/move.root").read_text())
    maximum = (1 << 64) - 1
    replay("two accounts", move, {"amount": 3},
           {"source": {"value": 7}, "destination": {"value": 2}}, 0,
           {"source": {"value": 4}, "destination": {"value": 5}}, 10000)
    replay("overflow rolls back debit", move, {"amount": 1},
           {"source": {"value": 7}, "destination": {"value": maximum}}, 11,
           {"source": {"value": 7}, "destination": {"value": maximum}}, 10000)

    one = batch("one counter", counter, [2], state, 0, None, {"state": {"value": 9}})
    single = simulate(*counter, {"amount": 2}, state)
    check(set(single) == {"status", "accounts", "compute_units", "fee"}
          and all(one[k] == value for k, value in single.items()), "single compatibility")
    batch("eight increments", counter, [1] * 8, state, 0, None, {"state": {"value": 15}})
    batch("eighth fails", counter, [1] * 7 + [0], state, 13, 7, state)
    batch("first fails before overflow", counter, [0, maximum], state, 13, 0, state)
    batch("late addition overflow", counter, [1, maximum], state, 11, 1, state)

    balances = {"source": {"value": 7}, "destination": {"value": 2}}
    final = {"source": {"value": 0}, "destination": {"value": 9}}
    first = batch("two moves", move, [3, 4], balances, 0, None, final)
    reverse = batch("reversed order", move, [4, 3], balances, 0, None, final)
    check(first["transaction_sha256"] != reverse["transaction_sha256"], "order lost in digest")
    batch("late underflow", move, [6, 2, 0], balances, 11, 1, balances)
    batch("first fails before invalid amount", move, [8, 0], balances, 11, 0, balances)
    full = {"source": {"value": 7}, "destination": {"value": maximum - 1}}
    batch("late overflow after debit", move, [1, 2], full, 11, 1, full)

    for inputs in ([], [{"amount": 1}] * 9, {"amount": 1}, None):
        invalid("invalid batch", counter, inputs, state, "1 to 8", simulate_batch)
    for item in ({}, None, {"amount": True}, {"amount": maximum + 1}, {"amount": 1, "x": 0}):
        invalid("malformed second input", counter, [{"amount": 0}, item], state,
                "instructions[1]", simulate_batch)
    fields = {f"x{i}": i for i in range(16)}
    wide = build("program large_packet\ninput " + " ".join(f"{k}:u64" for k in fields)
                 + "\naccount state signer mut owned value:u64\nstate.value = x0\naccept\n")
    invalid("oversized batch", wide, [fields] * 8, state, "packet limit", simulate_batch)

    for value in (True, 1.0, "1", -1, maximum + 1):
        invalid(f"invalid amount {value!r}", counter, {"amount": value}, state, "u64")
    invalid("missing input", counter, {}, state, "inputs")
    invalid("missing account", counter, {"amount": 1}, {}, "accounts")
    invalid("missing field", counter, {"amount": 1}, {"state": {}}, "state")
    invalid("extra field", counter, {"amount": 1}, {"state": {"value": 1, "x": 2}}, "state")
    invalid("boolean state", counter, {"amount": 1}, {"state": {"value": False}}, "u64")
    narrow = build("program byte_value\ninput amount:u8\naccount state signer mut owned value:u8\n"
                   "state.value = amount\naccept\n")
    strings = {"state": {"value": "0"}}
    result = simulate(*narrow, {"amount": "255"}, strings, field_encoding="decimal")
    check(result["accounts"] == {"state": {"value": "255"}}, "decimal u8")
    for value in ("256", "1.0", "+1", " 1", "1\n", "９", "", True, None):
        invalid("invalid decimal field", narrow, {"amount": value}, strings, "u8",
                lambda *args: simulate(*args, field_encoding="decimal"))
    prefix = build("program view_data\naccount state owned prefix value:u64\naccept\n")
    invalid("dynamic data", prefix, {}, state, "fixed")
    cpi = build("\n".join(line for line in Path("examples/v15/custom.root").read_text().splitlines()
                          if not line.startswith("ensures ")) + "\n")
    invalid("external call", cpi, {"amount": 1}, {"user": {}, "ledger": {"value": 0},
                                               "service": {}}, "effects")
    invalid("external call in batch", cpi, [{"amount": 1}],
            {"user": {}, "ledger": {"value": 0}, "service": {}}, "effects", simulate_batch)


if __name__ == "__main__":
    main()
