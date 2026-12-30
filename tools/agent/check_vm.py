"""Signed transaction expectations, independent of the compiler's interpreter."""
from pathlib import Path

from rb import ir
from rb.agent_vm import simulate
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


def invalid(label, program, inputs, before, reason):
    try:
        simulate(*program, inputs, before)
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

    for value in (True, 1.0, "1", -1, maximum + 1):
        invalid(f"invalid amount {value!r}", counter, {"amount": value}, state, "u64")
    invalid("missing input", counter, {}, state, "inputs")
    invalid("missing account", counter, {"amount": 1}, {}, "accounts")
    invalid("missing field", counter, {"amount": 1}, {"state": {}}, "state")
    invalid("extra field", counter, {"amount": 1}, {"state": {"value": 1, "x": 2}}, "state")
    invalid("boolean state", counter, {"amount": 1}, {"state": {"value": False}}, "u64")
    prefix = build("program view_data\naccount state owned prefix value:u64\naccept\n")
    invalid("dynamic data", prefix, {}, state, "fixed")
    cpi = build("\n".join(line for line in Path("examples/v15/custom.root").read_text().splitlines()
                          if not line.startswith("ensures ")) + "\n")
    invalid("external call", cpi, {"amount": 1}, {"user": {}, "ledger": {"value": 0},
                                               "service": {}}, "effects")


if __name__ == "__main__":
    main()
