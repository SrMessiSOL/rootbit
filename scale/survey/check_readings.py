"""Independent survey-log conformance driver. Run offline with Python 3.12,
solders 0.29 and the reviewed rb package on the import path.

No RPC, wallet files or live assets. Each case creates its own local bank and
disposable fee payer. Exit status 1 means a mismatch or an incomplete run.
"""

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
import sys
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata, TransactionMetadata

from rb import ir
from rb.compiler import compile_program


def source(layout):
    region = " samples:opaque57" if layout == "fixed" else ""
    table = "log.samples" if layout == "fixed" else "tail(log)"
    return f"""program survey
checked integers
record Row code:u8 delta:i128 stamp:u16
input idx:u64 amount:i128 refuse:u8
account log mut owned prefix revision:u64{region}
view mut row = {table}[idx] as Row
    row.delta = row.delta + amount
endview
require refuse == 0 else 42
accept
"""


MINIMUM = -(1 << 127)
MAXIMUM = (1 << 127) - 1
LIMB = 1 << 64
PREFIX = 8
STRIDE = 19


@dataclass(frozen=True)
class Case:
    name: str
    before: bytes
    index: int
    amount: int
    refuse: int = 0

    def instruction_data(self):
        return (pack("<Q", self.index) + self.amount.to_bytes(16, "little", signed=True)
                + bytes([self.refuse]))


def survey(rows, index, original, extra=0):
    # Nonuniform sentinels make neighboring rows and packed fields distinguishable.
    data = bytearray.fromhex("93 f1 27 ac e5 0d 74 bb")
    for i in range(rows):
        value = original if i == index else (-1 if i % 2 else 1) * ((i + 3) << 81 | 0x53A7)
        data.append((37 * i + 0xA1) % 256)
        data.extend(value.to_bytes(16, "little", signed=True))
        data.extend(pack("<H", 0xDCFE - i))
    data.extend(range(1, extra + 1))
    return bytes(data)


def cases(layout):
    # Run the same arithmetic at the first, middle and final row in both layouts.
    arithmetic = [
        ("small", 13, 27),
        ("change-sign", 13, -17),
        ("to-zero", -13, 13),
        ("cross-i64-max", (1 << 63) - 1, 1),
        ("cross-i64-min", -(1 << 63), -1),
        ("low-carry", LIMB - 1, 1),
        ("low-borrow", LIMB, -1),
        ("negative-borrow", -LIMB, -1),
        ("negative-carry", -LIMB - 1, 1),
        ("wide-positive", (1 << 118) + LIMB - 1, (1 << 99) + 7),
        ("wide-negative", -(1 << 112), -(1 << 94) - 17),
        ("cancel-extremes", MINIMUM, MAXIMUM),
        ("input-min", 0, MINIMUM),
        ("input-max", 0, MAXIMUM),
        ("keep-min", MINIMUM, 0),
        ("keep-max", MAXIMUM, 0),
        ("reach-min", MINIMUM + 1, -1),
        ("reach-max", MAXIMUM - 1, 1),
        ("underflow", MINIMUM, -1),
        ("overflow", MAXIMUM, 1),
        ("underflow-input", -1, MINIMUM),
        ("overflow-input", 1, MAXIMUM),
        ("underflow-double", MINIMUM, MINIMUM),
        ("overflow-double", MAXIMUM, MAXIMUM),
    ]
    for ordinal, (name, old, amount) in enumerate(arithmetic):
        index = ordinal % 3
        yield Case(name, survey(3, index, old), index, amount)
    for index in (3, 4, 1 << 32, LIMB - 1):
        yield Case(f"invalid-index-{index}", survey(3, index, 0), index, 1)
    for index, flag in enumerate((1, 2, 255)):
        # The paired successful instruction proves the write would change bytes.
        before = survey(3, index, -LIMB - 5)
        yield Case(f"commit-{index}", before, index, LIMB + 11)
        yield Case(f"late-refusal-{index}", before, index, LIMB + 11, flag)

    if layout == "tail":
        yield Case("empty", survey(0, 0, 0), 0, 1)
        for rows in (1, 2, 4, 5, 6, 7, 8, 9, 17, 257):
            index = rows - 1
            before = survey(rows, index, LIMB - 9)
            yield Case(f"last-of-{rows}", before, index, 13)
            yield Case(f"past-{rows}", before, rows, 13)
        for residue in range(1, STRIDE):
            # Index zero names a complete row. Only the trailing length is wrong.
            before = survey(2, 0, 5, extra=residue)
            yield Case(f"fragment-{residue}", before, 0, 7)


def expected(case, layout):
    """Model the packed record directly using unbounded Python arithmetic."""
    rows, remainder = divmod(len(case.before) - PREFIX, STRIDE)
    if layout == "tail" and remainder:
        return "fragment", case.before
    if case.index >= (3 if layout == "fixed" else rows):
        return "bounds", case.before
    start = PREFIX + STRIDE * case.index + 1
    stop = start + 16
    old = int.from_bytes(case.before[start:stop], "little", signed=True)
    total = old + case.amount
    if not MINIMUM <= total <= MAXIMUM:
        return "overflow", case.before
    if case.refuse:
        return "refusal", case.before
    return "commit", (case.before[:start] + total.to_bytes(16, "little", signed=True)
                      + case.before[stop:])


def outcome(result):
    if isinstance(result, TransactionMetadata):
        return "commit"
    if not isinstance(result, FailedTransactionMetadata):
        raise TypeError(f"unexpected VM result {type(result)}")
    # A fee, loader or VM failure cannot stand in for a deliberate rejection.
    error = result.err()
    detail = getattr(error, "err", None)
    if getattr(error, "index", None) == 0:
        code = getattr(detail, "code", None)
        if isinstance(code, int):
            return f"custom-{code}"
    raise RuntimeError(f"unexpected transaction failure {error!r}")


def run_case(elf, layout, case):
    kind, wanted = expected(case, layout)
    vm = LiteSVM()
    program, log = Pubkey.new_unique(), Pubkey.new_unique()
    payer = Keypair()
    vm.add_program(program, elf)
    vm.set_account(payer.pubkey(), Account(10_000_000, b"", Pubkey.default()))
    balance = vm.minimum_balance_for_rent_exemption(len(case.before)) + 1_000_000
    vm.set_account(log, Account(balance, case.before, program))
    instruction = Instruction(program, case.instruction_data(), [AccountMeta(log, False, True)])
    tx = Transaction.new_signed_with_payer([instruction], payer.pubkey(), [payer], vm.latest_blockhash())
    result = vm.send_transaction(tx)
    after = vm.get_account(log)
    if after is None or after.owner != program or after.lamports != balance or after.executable:
        raise AssertionError("missing survey log or changed account metadata")
    actual = bytes(after.data)
    if actual != wanted:
        offset = next((i for i, (a, b) in enumerate(zip(actual, wanted)) if a != b),
                      min(len(actual), len(wanted)))
        raise AssertionError(f"{kind} mismatch at byte {offset}, expected "
                             f"{wanted[offset:offset+16].hex()} ({len(wanted)} bytes), "
                             f"got {actual[offset:offset+16].hex()} ({len(actual)} bytes)")
    status = outcome(result)
    wanted_status = {"commit": "commit", "bounds": "custom-13", "fragment": "custom-13",
                     "refusal": "custom-42", "overflow": "custom-11"}[kind]
    if status != wanted_status:
        raise AssertionError(f"expected {kind} ({wanted_status}), observed {status}")
    return kind, status


def indices():
    """A scalar name carries the same meaning as an ordinary fixed-region index."""
    for name in ("idx", "key_at", "key_matches"):
        text = f"""program reading
checked integers
record Sample height:u64
input {name}:u64
account log owned prefix revision:u64 samples:opaque24
view row = log.samples[{name}] as Sample
    require row.height > 0 else 17
endview
accept
"""
        elf = compile_program(ir.encode(text))[0]
        print(name, sha256(elf).hexdigest())


def main():
    groups = []
    for layout in ("fixed", "tail"):
        vectors = list(cases(layout))
        for optimize in (False, True):
            counts, failures = Counter(), []
            group = dict(layout=layout, optimize=optimize, planned=len(vectors),
                         passed=0, outcomes=counts, failures=failures)
            groups.append(group)
            try:
                text = source(layout)
                group["source_sha256"] = sha256(text.encode()).hexdigest()
                elf = compile_program(ir.encode(text), optimize=optimize)[0]
                group["elf_sha256"] = sha256(elf).hexdigest()
                group["elf_bytes"] = len(elf)
            except Exception as exc:
                failures.append(dict(case="compile", error=repr(exc)))
                continue
            for case in vectors:
                try:
                    kind, status = run_case(elf, layout, case)
                    counts[f"{kind}/{status}"] += 1
                    group["passed"] += 1
                except Exception as exc:
                    failures.append(dict(case=case.name, error=repr(exc)))
    passed = sum(group["passed"] for group in groups)
    planned = sum(group["planned"] for group in groups)
    print(json.dumps(dict(planned=planned, passed=passed, groups=groups), indent=2))
    return 0 if passed == planned and planned == 214 else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--indices"]:
        indices()
    else:
        raise SystemExit(main())
