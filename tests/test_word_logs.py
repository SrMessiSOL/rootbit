"""Signed event order, data effects and binary capability boundaries."""
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


INVENTORY = """program inventory
checked integers
input tag:u8 amount:u64
account stock mut owned units:u64
let before:u64 = stock.units
require amount <= before else 97
stock.units = before - amount
log64(tag, before, amount, stock.units, 0)
accept
"""
METER = """program meter
checked integers
input tag:u8 reading:u64
account data mut owned current:u64
data.current = reading
log64(9, 18446744073709551615, reading, tag, data.current)
accept
"""


class LogEncoding(unittest.TestCase):
    def test_capability(self):
        encoded = ir.encode(METER)
        self.assertEqual(ir.header(encoded), (6, ir.CHECKED | ir.WORD_LOG))
        self.assertEqual(ir.decode(encoded)[-2][0], "__rbi_log64")
        plain = ir.encode(METER.split("log64")[0] + "accept\n")
        self.assertEqual(ir.header(plain), (5, ir.CHECKED))
        with self.assertRaises(ValueError):
            ir.decode(encoded[:5] + b"\x01" + encoded[6:])
        with self.assertRaises(ValueError):
            ir.decode(ir.EXTENDED_71 + bytes([1, 2]) + plain[5:])
        with self.assertRaises(ValueError):
            ir.decode(encoded.replace(b"__rbi_log64", b"__rbi_log65"))

    def test_source_rejections(self):
        for replacement in ("log64(1,2,3,4)", "log64(1,2,3,4,5,6)",
                            "log64(1,2,3,4,u128(reading))", "log64(1,2,3,4,i64(5))",
                            "log64(1,2,3,4,5)\ndata.current = 8",
                            "if tag == 9\nlog64(1,2,3,4,5)\nend"):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                ir.encode(METER.split("log64")[0] + replacement + "\naccept\n")

    def test_no_post_call_read(self):
        src = """program payment
checked integers
input tag:u8 amount:u64
account payer signer mut
account receiver mut
callee system "11111111111111111111111111111111"
invoke(system,[write_sign(payer),write(receiver)],[u8(2),u8(0),u8(0),u8(0),u64(amount)])
log64(tag, amount, 0, 0, 0)
accept
"""
        compile_program(ir.encode(src))
        for operand in ("payer.lamports", "amount + 1"):
            with self.assertRaisesRegex(ValueError, "log64 after invoke"):
                ir.encode(src.replace("log64(tag, amount,", f"log64(tag, {operand},"))


@unittest.skipIf(LiteSVM is None, "requires solders")
class WordLogs(unittest.TestCase):
    def play(self, image, messages, initial, expected, logs, error=None):
        vm = LiteSVM()
        payer = Keypair()
        pid, state = Pubkey.new_unique(), Pubkey.new_unique()
        vm.airdrop(payer.pubkey(), 10**9)
        vm.add_program(pid, image)
        vm.set_account(state, Account(10**8, pack("<Q", initial), pid))
        ixs = [Instruction(pid, pack("<BQ", *msg), [AccountMeta(state, False, True)])
               for msg in messages]
        tx = Transaction.new_signed_with_payer(ixs, payer.pubkey(), [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        self.assertEqual(isinstance(result, FailedTransactionMetadata), error is not None)
        if error:
            self.assertIn(error, str(result.err()))
            result = result.meta()
        self.assertEqual(vm.get_account(state).data, pack("<Q", expected))
        self.assertEqual(vm.get_balance(payer.pubkey()), 10**9 - result.fee())
        self.assertEqual([line for line in result.logs() if line.startswith("Program log:")],
                         ["Program log: " + ", ".join(map(hex, words)) for words in logs])

    def test_events_before_and_after_failure(self):
        high = 2**64 - 1
        for enabled in (False, True):
            options = dict(typed_ranges=enabled, register_alloc=enabled, compact_math=enabled)
            image = bundle([(7, INVENTORY), (9, METER)],
                           errors={"custom.97": "ArithmeticOverflow"}, **options)
            event = (7, high, 2, high-2, 0)
            self.play(image, [(7, 2)], high, high-2, [event])
            self.play(image, [(7, high)], 1, 1, [], "ArithmeticOverflow")
            self.play(image, [(7, 2), (7, high)], high, high, [event], "ArithmeticOverflow")
            self.play(image, [(9, high-1), (7, 3)], 0, high-4,
                      [(9, high, high-1, 9, high-1), (7, high-1, 3, high-4, 0)])

    def test_payment_event_requires_successful_call(self):
        from solders.system_program import ID as system
        src = """program payment
checked integers
input tag:u8 amount:u64
account payer signer mut
account receiver mut
callee bank "11111111111111111111111111111111"
invoke(bank,[write_sign(payer),write(receiver)],[u8(2),u8(0),u8(0),u8(0),u64(amount)])
log64(tag, amount, 0, 0, 0)
accept
"""
        image = bundle([(1, src)], errors={"target.bank": "IncorrectProgramId"},
                       register_alloc=True, typed_ranges=True)
        for target, amount in ((system, 321), (system, 2**63), (Pubkey.new_unique(), 321)):
            vm, payer, recipient, pid = LiteSVM(), Keypair(), Pubkey.new_unique(), Pubkey.new_unique()
            vm.add_program(pid, image)
            vm.airdrop(payer.pubkey(), 10**9)
            vm.airdrop(recipient, 10**8)
            ix = Instruction(pid, pack("<BQ", 1, amount), [
                AccountMeta(payer.pubkey(), True, True), AccountMeta(recipient, False, True),
                AccountMeta(target, False, False)])
            tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
            result = vm.send_transaction(tx)
            success = target == system and amount == 321
            self.assertEqual(isinstance(result, FailedTransactionMetadata), not success)
            if target != system:
                self.assertIn("IncorrectProgramId", str(result.err()))
            meta = result if success else result.meta()
            lines = [line for line in meta.logs() if line.startswith("Program log: 0x")]
            self.assertEqual(lines, ["Program log: 0x1, 0x141, 0x0, 0x0, 0x0"] if success else [])
            self.assertEqual(vm.get_balance(recipient), 10**8 + (amount if success else 0))
