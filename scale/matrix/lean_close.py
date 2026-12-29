"""Isolated and linked fixed-record retirement against the pinned Lean Core ELF.

Every transaction also has a model expectation. Known first-error differences
are required explicitly. No partial run counts toward the matrix or the port.
"""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.system_program import transfer
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import (
    InstructionErrorCustom, InstructionErrorFieldless, TransactionErrorInstructionError,
)

from rb.dispatch import bundle
from scale.matrix import lean
from tools.check_bundle import check_bundle


SOURCE = Path(__file__).with_suffix(".root")
OPTIONS = dict(
    decode_first=True, owner_before_size=True, typed_ranges=True, register_alloc=True,
    record_bounds=True, compact_scan=True, compact_predicates=True,
    errors={
        "instruction": "InvalidInstructionData", "accounts": "NotEnoughAccountKeys",
        "extra_accounts": "InvalidArgument", "alias.beneficiary.portfolio": 1,
        "mut.portfolio": "InvalidAccountData", "owner.portfolio": "IllegalOwner",
        "size.portfolio": "InvalidAccountData", "mut.beneficiary": "InvalidAccountData",
        "signer.beneficiary": "MissingRequiredSignature", "custom.31": "AccountNotRentExempt",
        "custom.34": "ArithmeticOverflow",
    },
)
PROGRAM = Pubkey.from_bytes(bytes([91]) * 32)
RECORD = Pubkey.from_bytes(bytes([92]) * 32)
SYSTEM = Pubkey.default()
SLOT = 100_000
FUNDS = 20_000_000
MAX = (1 << 64) - 1
BAD_DATA = "InvalidAccountData"
BAD_SIGNER = "MissingRequiredSignature"
BAD_INSTRUCTION = "InvalidInstructionData"


@dataclass(frozen=True)
class Case:
    name: str
    error: str | int | None = None
    index: int = 0
    rootbit_error: str | None = None
    flips: tuple = ()
    flags: tuple = ()
    size: int = 904
    funds: int = FUNDS
    balance: int = 2_000_000


def cases():
    yield Case("close")
    yield Case("inactive payload", flags=("dirty",))
    yield Case("external recipient", flags=("external",))
    yield Case("one lamport", funds=1)
    yield Case("exact maximum", balance=MAX - FUNDS)
    yield Case("refill", flags=("refill",))
    yield Case("close twice", "IllegalOwner", 1, flags=("again",))
    yield Case("refill then close", "IllegalOwner", 2, flags=("refill", "again"))
    yield Case("overflow", "ArithmeticOverflow", balance=MAX - FUNDS + 1)
    yield Case("missing signer", BAD_SIGNER, flags=("unsigned",))
    yield Case("read-only source", BAD_DATA, flags=("readonly",))
    yield Case("read-only recipient", BAD_DATA, flags=("locked",))
    yield Case("wrong owner", "IllegalOwner", flags=("foreign",))
    yield Case("missing source", "IllegalOwner", flags=("absent",))
    yield Case("wrong owner and length", "IllegalOwner", size=903, flags=("foreign",))
    yield Case("short", BAD_DATA, size=903)
    yield Case("long", BAD_DATA, size=905)
    yield Case("invalid magic", 100, flips=(3,))
    yield Case("trailing data", BAD_INSTRUCTION, flags=("extra_byte",))
    yield Case("missing account", "NotEnoughAccountKeys", flags=("missing", "unsigned"))
    yield Case("extra account", "InvalidArgument", flags=("extra",))
    yield Case("duplicate valid account", 1, flags=("alias",))
    for word in range(4):
        yield Case(f"key word {word}", 111, flips=(47 + word * 8,))
        yield Case(f"nonzero balance {word}", 119, flips=(111 + word * 8,))
    for place in range(8):
        yield Case(f"active place {place}", 119, flips=(136 + 96 * place,))
    yield Case("magic before key", 100, flips=(1, 71))
    yield Case("key before capital", 111, flips=(71, 104))
    yield Case("occupied before overflow", 119, flips=(808,), balance=MAX)
    # Require the actual differences instead of accepting any two rejections.
    yield Case("read-only unsigned", BAD_DATA, rootbit_error=BAD_SIGNER, flags=("locked", "unsigned"))
    yield Case("magic and missing signer", 100, rootbit_error=BAD_SIGNER, flips=(0,), flags=("unsigned",))
    yield Case("owner and trailing data", "IllegalOwner", rootbit_error=BAD_INSTRUCTION,
               flags=("foreign", "extra_byte"))
    yield Case("magic and trailing data", 100, rootbit_error=BAD_INSTRUCTION, flips=(0,), flags=("extra_byte",))


def require(value, description):
    if not value:
        raise ValueError(description)


def extend(routes=(), options=None, *, ordered=True):
    source = SOURCE.read_text(encoding="utf-8")
    routes = list(routes)
    require(all(tag != 19 for tag, _ in routes), "close is already integrated")
    combined = [*routes, (19, source)]
    flags = dict(OPTIONS if options is None else options)
    errors = flags["errors"]
    require(all(errors.get(k, v) == v for k, v in OPTIONS["errors"].items()), "incompatible close ABI")
    flags["errors"] = {**errors, **OPTIONS["errors"]}
    if ordered:
        flags["header_guards"] = {**flags.get("header_guards", {}), source: 2}
    if flags.get("dispatch_order") is not None:
        require(type(flags["dispatch_order"]) in (tuple, list), "expected an ordered selector list")
        flags["dispatch_order"] = (*flags["dispatch_order"], 19)
    return combined, flags


def build(routes=(), options=None, *, ordered=True):
    combined, flags = extend(routes, options, ordered=ordered)
    image = bundle(combined, **flags)
    report = check_bundle(combined, image, reads=True, **flags)
    handler, = (h for h in report["handlers"] if h["selectors"] == [19])
    proof = handler["fixed_close"]
    require(proof["authority_offset"] == 128 and proof["zero_range"] == [40, 992]
            and proof["credit_range"] == [72, 80], "unexpected retirement frame")
    read, = handler["scalar_reads"]
    require(read["account"] == "portfolio" and read["width"] == 1
            and all(read["induction"][k] == v for k, v in
                    dict(count=8, offset=136, stride=96, extent=904).items()),
            "expected one linked eight-record active-byte read")
    return image, report


def instruction_error(index, error):
    if error is None:
        return None
    reason = (InstructionErrorCustom(error) if isinstance(error, int)
              else getattr(InstructionErrorFieldless, error))
    return TransactionErrorInstructionError(index, reason)


def replace_funds(account, funds):
    return Account(funds, account.data, account.owner, account.executable, account.rent_epoch)


def portfolio_data(case, dst):
    raw = bytearray(case.size)
    raw[:4] = b"PFLO"
    raw[40:72] = bytes(dst)
    raw[72:104] = bytes(PROGRAM)
    if "dirty" in case.flags:
        raw[4:40] = b"\x93" * 36
        for i in range(136, 904, 96):
            raw[i+1:i+96] = b"\x7f" * 95
    return raw


def execute(image, case, *, baseline_order=False, tag=19, record=portfolio_data):
    # Deterministic local-only signers and transactions in independent banks.
    payer, owner = (Keypair.from_seed(bytes([i]) * 32) for i in (1, 2))
    dst = owner.pubkey()
    flags = case.flags
    src = dst if "alias" in flags else RECORD
    vm = LiteSVM()
    vm.warp_to_slot(SLOT)
    vm.add_program(PROGRAM, image)
    vm.airdrop(payer.pubkey(), 10**9)
    raw = record(case, dst)
    require(len(raw) == case.size, f"{case.name}, wrong record length")
    for offset in case.flips:
        raw[offset] ^= 0x80
    vm.set_account(dst, Account(case.balance, b"abc", RECORD if "external" in flags else PROGRAM))
    if "absent" not in flags:
        vm.set_account(src, Account(case.funds, bytes(raw), SYSTEM if "foreign" in flags else PROGRAM))
    signed = "unsigned" not in flags
    accounts = [AccountMeta(src, False, "readonly" not in flags)]
    if "missing" not in flags:
        accounts.append(AccountMeta(dst, signed, "locked" not in flags))
    if "extra" in flags:
        accounts.append(AccountMeta(payer.pubkey(), True, True))
    ix = Instruction(PROGRAM, bytes([tag]) + b"x" * ("extra_byte" in flags), accounts)
    instructions = [ix]
    if "refill" in flags:
        instructions.append(transfer(dict(from_pubkey=payer.pubkey(), to_pubkey=src, lamports=FUNDS)))
    if "again" in flags:
        instructions.append(ix)
    tx = Transaction.new_signed_with_payer(instructions, payer.pubkey(),
                                          [payer, owner] if signed else [payer], vm.latest_blockhash())
    before = [vm.get_account(k) for k in (src, dst, payer.pubkey())]
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    error = result.err() if failed else None
    expected = case.rootbit_error if baseline_order and case.rootbit_error else case.error
    require(error == instruction_error(case.index, expected), f"{case.name}, got {error}, expected {expected}")
    # Only a committed close can transfer the entire record balance. A system
    # refill in the same transaction must revive an empty system-owned record.
    old, recipient, wallet = before
    spent = meta.fee()
    if expected is None:
        recipient = replace_funds(recipient, recipient.lamports + old.lamports)
        old = None
        if "refill" in flags:
            spent += FUNDS
            old = Account(FUNDS, b"", SYSTEM)
    expected_state = [old, recipient, replace_funds(wallet, wallet.lamports - spent)]
    state = [vm.get_account(k) for k in (src, dst, payer.pubkey())]
    require(state == expected_state, f"{case.name}, state or fee rollback")
    logs = [s for s in meta.logs() if s.startswith("Program log:")]
    event = f"Program log: {tag:#x}, {SLOT:#x}, 0x0, 0x0, 0x0"
    require(logs == ([event] if expected is None or case.index else []), f"{case.name}, events")
    require(not any(meta.inner_instructions()) and not meta.return_data().data, f"{case.name}, CPI or data")
    return (bytes(tx), before, state, meta.fee(), meta.return_data(), logs), meta.compute_units_consumed()


def compare(image, reference, suite, tag, record, *, ordered=True):
    require(sha256(reference).hexdigest() == lean.LEAN_SHA, "unexpected Lean Core image")
    rows = []
    for case in suite:
        control, lean_cu = execute(reference, case, tag=tag, record=record)
        actual, rootbit_cu = execute(image, case, tag=tag, record=record, baseline_order=not ordered)
        require(control == actual and min(lean_cu, rootbit_cu) > 0, case.name)
        signed, before, state, fee, _, logs = actual
        rows.append(dict(
            case=case.name, index=case.index if case.error is not None else None,
            lean_error=case.error, rootbit_error=case.error if ordered else case.rootbit_error or case.error,
            lean_cu=lean_cu, rootbit_cu=rootbit_cu, fee=fee, logs=logs,
            tx_sha256=sha256(signed).hexdigest(),
            before=[sha256(bytes(a)).hexdigest() if a else None for a in before],
            after=[sha256(bytes(a)).hexdigest() if a else None for a in state],
        ))
    return rows


def histories(image, reference, *, ordered=True):
    rows = compare(image, reference, cases(), 19, portfolio_data, ordered=ordered)
    require(len(rows) == 45 and len({r["case"] for r in rows}) == 45
            and sum(r["lean_error"] is None for r in rows) == 6, "incomplete close suite")
    return rows


def measure(port):
    lean.check_port(port)
    reference = (port / "lean_core" / "fixtures" / "core-54c7ebe.elf").read_bytes()
    prior, _ = build(ordered=False)
    image, report = build()
    baseline = histories(prior, reference, ordered=False)
    rows = histories(image, reference)
    for a, b in zip(baseline, rows, strict=True):
        require(all(a[k] == b[k] for k in a if k not in ("rootbit_error", "rootbit_cu")),
                "different close fixtures or effects")
    lean.check_port(port)
    return dict(core=lean.CORE, port=lean.PORT, lean_sha256=lean.LEAN_SHA,
                effect=report["handlers"][0]["fixed_close"], prior_bytes=len(prior), baseline=baseline,
                rootbit_sha256=sha256(image).hexdigest(), rootbit_bytes=len(image), rows=rows)


def summary(report):
    rows = report["rows"]
    gaps = [row for row in report["baseline"] if row["lean_error"] != row["rootbit_error"]]
    commits = sum(row["lean_error"] is None for row in rows)
    rollbacks = len(rows) - commits
    require((commits, rollbacks, len(gaps)) == (6, 39, 4)
            and all(r["lean_error"] == r["rootbit_error"] for r in rows)
            and len(set(row["case"] for row in rows)) == len(rows), "incomplete close suite")
    close = next(row for row in rows if row["case"] == "close")
    lines = [
        "### Lean Core 19 · isolated signed close",
        "",
        f"{commits} matching commits and {rollbacks} matching rollbacks including first errors.",
        f"Direct close used {close['rootbit_cu']} Rootbit CU and {close['lean_cu']} Lean CU.",
        f"The isolated Rootbit image goes from {report['prior_bytes']} to {report['rootbit_bytes']} bytes.",
        "The linked checker proves the local close effect under the documented ABI and syscall assumptions.",
        "",
        "| Combined fault | Default order | Ordered and Lean |",
        "|---|---|---|",
    ]
    for row in gaps:
        lines.append(f"| {row['case']} | {row['rootbit_error']} | {row['lean_error']} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = measure(args.port.resolve())
    body = summary(report)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "lean-close.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (args.out / "lean-close.md").write_text(body, encoding="utf-8")
    print(body)


if __name__ == "__main__":
    main()
