"""Signed readings in static regions and variable-length sensor logs."""

import struct
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.semantics import analyze

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ModuleNotFoundError:
    LiteSVM = None


MIN, MAX = -(1 << 127), (1 << 127) - 1
BASE = """program calibrate
checked integers
record Reading device:u16 drift:i128 flags:u8
input index:u64 correction:i128 reject:u8
account log mut owned prefix revision:u64 kind:u8
account report mut owned previous:i128 current:i128 negative:u8
view mut point = tail(log)[index] as Reading
    let old = point.drift
    point.drift = old + correction
    let result:i128 = point.drift
endview
log.revision = log.revision + 1
report.previous = old
report.current = result
if result < 0
    report.negative = 1
else
    report.negative = 0
end
require reject == 0 else 86
accept
"""
FIXED = BASE.replace("kind:u8", "kind:u8 samples:opaque57").replace("tail(log)", "log.samples")


def pack(value):
    return value.to_bytes(16, "little", signed=True)


def reading(old):
    return b"\xee\x17" + pack(old) + b"\xd3"


class SignedRules(unittest.TestCase):
    def test_types_and_private_expansion(self):
        for source in (BASE, FIXED):
            raw, typed = ir.encode_typed(source)
            capabilities = ir.CHECKED | (ir.TAIL_STORE if source == BASE else 0)
            self.assertEqual(raw[:5], ir.EXTENDED + bytes([capabilities]))
            self.assertNotIn(b"__rbi_view_", raw)
            self.assertIn("log", {w.split(".")[0] for w in typed.analysis.entry.writes})
            for old, invalid in (
                ("let old =", "let old:u128 ="),
                ("old + correction", "u128(7)"),
                ("view mut point", "view point"),
                ("log mut owned", "log owned"),
                ("log mut owned", "log mut"),
            ):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    ir.encode(source.replace(old, invalid))
        for expression in ("__rbi_view_read_i128(u128(0))", "__rbi_view_write_i128(i128(-1))"):
            text = f"program raw\nchecked integers\nlet value = {expression}\naccept\n"
            for check in (ir.encode, analyze):
                with self.subTest(expression=expression), self.assertRaises(ValueError):
                    check(text)


@unittest.skipIf(LiteSVM is None, "solders required")
class SignedMemory(unittest.TestCase):
    def run_one(self, elf, data, index, correction, expected, *, error=None, reject=0):
        vm = LiteSVM()
        program, log, report = (Pubkey.new_unique() for _ in range(3))
        payer = Keypair()
        vm.add_program(program, elf)
        vm.airdrop(payer.pubkey(), 10**9)
        previous = b"\xab" * 33
        vm.set_account(log, Account(10**9, data, program))
        vm.set_account(report, Account(10**9, previous, program))
        message = struct.pack("<Q", index) + pack(correction) + bytes([reject])
        instruction = Instruction(program, message, [
            AccountMeta(log, False, True), AccountMeta(report, False, True)
        ])
        tx = Transaction.new_signed_with_payer([instruction], payer.pubkey(), [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        self.assertEqual(isinstance(result, FailedTransactionMetadata), error is not None, str(result))
        if error is not None:
            self.assertIn(f"Custom({error})", str(result.err()))
            after, receipt = data, previous
        else:
            start = 9 + 19 * index + 2
            old = data[start:start + 16]
            after = struct.pack("<Q", 8) + data[8:start] + pack(expected) + data[start + 16:]
            receipt = old + pack(expected) + bytes([int(expected < 0)])
        self.assertEqual(vm.get_account(log), Account(10**9, after, program))
        self.assertEqual(vm.get_account(report), Account(10**9, receipt, program))

    def test_sign_and_checked_arithmetic(self):
        for source in (BASE, FIXED):
            for optimize in (True, False):
                elf = compile_program(ir.encode(source), optimize=optimize)[0]
                for i, (old, change) in enumerate((
                    (MIN, 0), (MAX, 0), (-1, 0), (0, 0), (1, -2), (-1, 2),
                    (0, MIN), (0, MAX), (MIN, MAX), (MAX, MIN), (MIN, 1),
                    (-(1 << 64), 1), (-(1 << 64), -1), ((1 << 64) - 1, 1),
                    (1 << 64, -(1 << 64)), (MAX, 1), (MIN, -1),
                )):
                    index = i % 3
                    rows = [reading(123), reading(-456), reading(789)]
                    rows[index] = reading(old)
                    data = struct.pack("<QB", 7, 19) + b"".join(rows)
                    if source == FIXED:
                        data += b"untouched"
                    answer = old + change
                    with self.subTest(fixed=source == FIXED, optimize=optimize, old=old, change=change):
                        self.run_one(elf, data, index, change, answer,
                                     error=None if MIN <= answer <= MAX else 11)
                data = struct.pack("<QB", 7, 19) + reading(-19) * 3
                self.run_one(elf, data, 1, 1, None, reject=1, error=86)
                self.run_one(elf, data, 3, 1, None, error=13)

    def test_limits_and_checked_casts(self):
        head = struct.pack("<QB", 7, 19)
        data = head + reading(MIN)
        elf = compile_program(ir.encode(BASE))[0]
        self.run_one(elf, data + b"\x00", 0, 1, None, error=13)
        self.run_one(elf, data, 2**64 - 1, 1, None, error=13)
        for rhs in ("i128(u128(old))", "i128(load128(report, 0))"):
            conversion = compile_program(ir.encode(BASE.replace("old + correction", rhs)))[0]
            self.run_one(conversion, data, 0, 0, None, error=11)
        difference = compile_program(ir.encode(BASE.replace("old + correction", "old - correction")))[0]
        self.run_one(difference, data, 0, MIN, 0)

    def test_direct_assignments_and_shared_reads(self):
        # A field at the final unaligned offset of the last record must never
        # spill into the neighboring account or read a stale limb.
        head = struct.pack("<QB", 7, 19)
        before = head + reading(13) + reading(-91) + reading(MIN)
        for source in (BASE, FIXED):
            region = "tail(log)" if source == BASE else "log.samples"
            shared = source.replace(
                "    let result:i128 = point.drift",
                f"endview\nview checked_row = {region}[index] as Reading\n"
                "    let result:i128 = checked_row.drift",
            )
            for rhs, change, answer in (
                ("point.drift + correction", 1, MIN + 1),
                ("correction", MAX, MAX),
                (str(MIN), 0, MIN),
            ):
                elf = compile_program(ir.encode(shared.replace("old + correction", rhs)))[0]
                self.run_one(elf, before, 2, change, answer)
