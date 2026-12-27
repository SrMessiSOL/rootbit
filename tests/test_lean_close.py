"""Stored refund authority on a fixed rental receipt, independent of the matrix."""

import unittest
from unittest.mock import patch

from rb import ir, numeric, verify
from rb.compiler import Compiler, compile_program
from rb.language import Program

try:
    from solders.account import Account
    from solders.compute_budget import set_compute_unit_limit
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
except ImportError:
    LiteSVM = None


CLOSE = "close(receipt, renter, receipt.refund)"
RECEIPT = """program release
checked integers
input tag:u8
account receipt mut owned active:u8 serial:u64 refund:pubkey
account renter mut signer
require receipt.active == 0 else 61
let saved:u64 = receipt.serial
close(receipt, renter, receipt.refund)
log64(tag, saved, 0, 0, 0)
accept
"""
PLAIN = RECEIPT.replace("log64(tag, saved, 0, 0, 0)\n", "")
PUBLIC = RECEIPT.replace("mut signer", "mut").replace(
    "receipt.refund)", "public_refund(receipt.refund))")


class StoredKeyClose(unittest.TestCase):
    def test_public_refund_is_explicit_and_rechecked(self):
        blob, typed = ir.encode_typed(PUBLIC)
        self.assertEqual(typed.analysis.entry.writes, ("receipt", "renter"))
        compile_program(blob)
        for expr in ("receipt.refund", "public_refund()", "public_refund(receipt.key)",
                     "public_refund(receipt.serial)", "public_refund(renter.key)",
                     "public_refund(receipt.refund, renter.key)", "other(receipt.refund)",
                     "public_refund(public_refund(receipt.refund))"):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                ir.encode(PUBLIC.replace("public_refund(receipt.refund)", expr))
        with self.assertRaises(ValueError):
            ir.encode(PUBLIC.replace("let saved", "receipt.refund = renter.key\nlet saved"))
        program = Program(blob)
        action = next(row[1] for _, row in program.body if row[0] == "close")
        action.args[2] = action.args[2].args[0]
        with self.assertRaisesRegex(ValueError, "signed recipient"):
            Compiler(program).build()

    def test_policy_and_legacy(self):
        blob, typed = ir.encode_typed(PLAIN)
        self.assertEqual(typed.analysis.entry.writes, ("receipt", "renter"))
        self.assertEqual(ir.decode(blob)[-2][0], "close")
        compile_program(blob)
        with self.assertRaisesRegex(ValueError, "verification"):
            Compiler(Program(blob)).build(verify_all=True)
        with self.assertRaisesRegex(ValueError, "verification"):
            verify.paths(Program(blob))
        legacy = PLAIN.replace(CLOSE, "close(receipt, renter)").replace("renter mut signer", "renter mut")
        with self.assertRaises(ValueError):
            compile_program(ir.encode(legacy))
        compile_program(ir.encode(legacy.replace("receipt mut owned", "receipt mut owned signer")))

    def test_invalid_roles_effects_and_logs(self):
        for old, new in (
            ("checked integers", ""), ("mut signer", "mut"), ("mut signer", "signer"),
            ("mut owned", "owned"), ("mut owned", "mut"), ("mut owned", "mut owned prefix"),
            ("mut owned", "mut owned runtime_data"), ("mut owned", "mut owned grow"),
            ("refund:pubkey", "refund:pubkey padding:opaque4096"),
            ("receipt.refund)", "receipt.owner)"), ("receipt.refund)", "receipt.key)"),
            ("receipt.refund)", "receipt.serial)"), ("receipt.refund)", "renter.key)"),
            ("receipt.refund)", "receipt.refund, tag)"), (CLOSE, "close(receipt, receipt, receipt.refund)"),
            (CLOSE, "close_pda(receipt, renter, receipt.refund)"),
            (CLOSE, "receipt.refund = renter.key\n" + CLOSE),
            (CLOSE, "receipt.serial = 1\n" + CLOSE),
            (CLOSE, "move_lamports(receipt, renter, receipt.lamports)\n" + CLOSE),
            (CLOSE, CLOSE + "\nrequire tag == 0"), (CLOSE, "if tag == 0\n" + CLOSE + "\nend"),
            (CLOSE, "for i in 0..2\n" + CLOSE + "\ndone"),
            ("tag, saved", "tag, receipt.serial"), ("tag, saved", "tag, saved + 1"),
            ("account renter", "account other mut owned grow a:u8\naccount renter"),
        ):
            with self.subTest(change=new), self.assertRaises(ValueError):
                compile_program(ir.encode(RECEIPT.replace(old, new)))

    def test_physical_ir_rechecks(self):
        physical, layout = numeric.lower(RECEIPT)
        for old, new in (
            ("mut signer", "mut"), ("mut owned", "mut owned runtime_data"),
            ("receipt.refund)", "receipt.key)"), ("receipt.refund)", "receipt.serial)"),
            ("receipt.refund)", "renter.key)"), ("receipt.refund)", "receipt.owner)"),
            (CLOSE, "receipt.refund = renter.key\n" + CLOSE),
            (CLOSE, CLOSE + "\nlet extra = 2"),
            (CLOSE, "move_lamports(receipt, renter, receipt.lamports)\n" + CLOSE),
            (CLOSE, "if tag == 0\n" + CLOSE + "\nend"),
            ("account renter", "account other mut owned grow a:u8\naccount renter"),
        ):
            self.assertIn(old, physical)
            with self.subTest(change=new), patch("rb.numeric.lower", return_value=(physical.replace(old, new), layout)):
                with self.assertRaises(ValueError):
                    compile_program(ir.encode("unused"))


@unittest.skipIf(LiteSVM is None, "install solders for signed close transactions")
class Rental(unittest.TestCase):
    def execute(self, image, padding, extra, *, reason=None, flip=None, signed=True, balance=10**7,
                refill=False, budget=None):
        vm = LiteSVM()
        payer, owner = Keypair(), Keypair()
        pid, src, dst = Pubkey.new_unique(), Pubkey.new_unique(), owner.pubkey()
        vm.add_program(pid, image)
        vm.airdrop(payer.pubkey(), 10**9)
        key = bytearray(bytes(dst))
        if flip is not None:
            key[flip] ^= 1
        receipt = Account(40_000_000, b"\0" + (731).to_bytes(8, "little") + key + b"x" * padding, pid)
        recipient = Account(balance, b"rent", pid)
        vm.set_account(src, receipt)
        vm.set_account(dst, recipient)
        metas = []
        for _ in range(extra):
            address = Pubkey.new_unique()
            vm.set_account(address, Account(2_000_000, b"", pid))
            metas.append(AccountMeta(address, False, False))
        metas.extend((AccountMeta(src, False, True), AccountMeta(dst, signed, True)))
        instructions = [Instruction(pid, b"\x07", metas)]
        if budget:
            instructions.insert(0, set_compute_unit_limit(budget))
        if refill:
            instructions.append(transfer(dict(from_pubkey=payer.pubkey(), to_pubkey=src, lamports=10**7)))
        tx = Transaction.new_signed_with_payer(instructions, payer.pubkey(),
                                              [payer, owner] if signed else [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        if reason is None:
            self.assertNotIsInstance(result, FailedTransactionMetadata, str(result))
            self.assertEqual(vm.get_account(dst), Account(balance + receipt.lamports, recipient.data, pid))
            self.assertEqual(vm.get_account(src), Account(10**7, b"", Pubkey.default()) if refill else None)
            self.assertIn("Program log: 0x7, 0x2db, 0x0, 0x0, 0x0", result.logs())
            return result.compute_units_consumed()
        self.assertIsInstance(result, FailedTransactionMetadata)
        error = InstructionErrorCustom(reason) if isinstance(reason, int) else getattr(InstructionErrorFieldless, reason)
        self.assertEqual(result.err(), TransactionErrorInstructionError(int(bool(budget)), error))
        if budget:
            self.assertEqual(result.meta().compute_units_consumed(), budget)
            if reason == "ProgramFailedToComplete":
                self.assertIn("exceeded CUs meter", result.meta().logs()[-1])
        self.assertEqual(vm.get_account(src), receipt)
        self.assertEqual(vm.get_account(dst), recipient)

    def test_public_beneficiary_and_explicit_signer(self):
        image = compile_program(ir.encode(PUBLIC))[0]
        self.execute(image, 0, 0, signed=True)
        self.execute(image, 0, 0, signed=False, refill=True)
        used = self.execute(image, 0, 0, signed=False, budget=100_000)
        self.execute(image, 0, 0, signed=False, budget=used-1, reason="ProgramFailedToComplete")
        self.execute(image, 0, 0, signed=False, reason=11, balance=(1 << 64)-1)
        for index in (7, 15, 23, 31):
            self.execute(image, 0, 0, signed=False, reason=9, flip=index)
        explicit = PUBLIC.replace("renter mut", "renter mut signer")
        self.execute(compile_program(ir.encode(explicit))[0], 0, 0, signed=False, reason=3)

    def test_complete_key_clear_and_rollback(self):
        # Exercise both sides of the memset cutoff, including spilled bases.
        for padding, extra in ((0, 0), (214, 0), (215, 4), (4055, 4)):
            with self.subTest(padding=padding):
                text = RECEIPT.replace("account receipt", "".join(f"account a{i}\n" for i in range(extra))
                                       + "account receipt")
                if padding:
                    text = text.replace("refund:pubkey", f"refund:pubkey memo:opaque{padding}")
                image = compile_program(ir.encode(text))[0]
                args = image, padding, extra
                # Include the budget instruction itself in the calibration.
                used = self.execute(*args, budget=100_000)
                self.execute(*args, budget=used)
                self.execute(*args, refill=True)
                self.execute(*args, reason=3, signed=False)
                self.execute(*args, reason=11, balance=(1 << 64) - 1)
                self.execute(*args, reason="ProgramFailedToComplete", budget=used - 1)
                self.execute(*args, reason="ComputationalBudgetExceeded", budget=used - 4)
                for index in (0, 15, 23, 31):
                    self.execute(*args, reason=9, flip=index)
