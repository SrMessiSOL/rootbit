"""The supplied byte need not be canonical. Invalid seeds and wrong keys stay distinct."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle


SOURCE = """program register
checked integers
input tag:u8 bump:u8 late:u8
account receipt mut owned mark:u64
pda receipt = ["receipt", explicit_bump(bump)]
receipt.mark = 7
require late == 0 else 444
accept
"""


class BumpPolicy(unittest.TestCase):
    def test_opt_in_and_canonical_fallback(self):
        blob = ir.encode(SOURCE)
        self.assertIn("sol_create_program_address", compile_program(blob)[1])
        inline = compile_program(blob, inline_bump=True)[1]
        self.assertIn("sol_sha256", inline)
        self.assertIn("sol_curve_validate_point", inline)
        self.assertNotIn("sol_create_program_address", inline)
        self.assertEqual(compile_program(blob, False), compile_program(blob, False, inline_bump=True))
        canonical = ir.encode(SOURCE.replace(", explicit_bump(bump)", ""))
        self.assertEqual(compile_program(canonical), compile_program(canonical, inline_bump=True))
        for f in (lambda: compile_program(blob, inline_bump=1),
                  lambda: bundle([(1, SOURCE)], inline_bump="yes")):
            with self.assertRaisesRegex(ValueError, "bump policy"):
                f()

    @unittest.skipUnless(find_spec("solders"), "signed VM required")
    def test_every_supplied_byte_against_sdk_and_standard_syscall(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import (InstructionErrorCustom, InstructionErrorFieldless,
                                                 TransactionErrorInstructionError)
        pid = Pubkey.from_bytes(bytes([27])*32)
        payer = Keypair.from_seed(bytes([28])*32)
        wrong = Pubkey.from_bytes(bytes([29])*32)
        opts = dict(decode_first=True, errors={"pda.receipt": 777, "seeds.receipt": "InvalidSeeds"})
        images = [bundle([(1, SOURCE)], inline_bump=flag, **opts) for flag in (False, True)]
        self.assertGreater(len(images[1]), len(images[0]))
        seen = set()
        for bump in range(256):
            try:
                key = Pubkey.create_program_address([b"receipt", bytes([bump])], pid)
            except Exception as exc:
                if type(exc).__name__ != "PubkeyError" or str(exc) != "Provided seeds do not result in a valid address":
                    raise
                key = None
            # The wrong key must never mask a failing derivation. A later
            # failed condition must undo an already successful store.
            if key is None:
                cases = [(wrong, 0, InstructionErrorFieldless.InvalidSeeds)]
            else:
                cases = [(key, 0, None), (wrong, 0, InstructionErrorCustom(777)),
                         (key, 1, InstructionErrorCustom(444))]
            seen.add(key is not None)
            for target, late, error in cases:
                ix = Instruction(pid, bytes([1, bump, late]), [AccountMeta(target, False, True)])
                tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], LiteSVM().latest_blockhash())
                costs = []
                for image in images:
                    vm = LiteSVM()
                    vm.add_program(pid, image)
                    vm.set_account(payer.pubkey(), Account(10**8, b"", Pubkey.default()))
                    vm.set_account(target, Account(10**8, pack("<Q", 5), pid))
                    result = vm.send_transaction(tx)
                    failed = isinstance(result, FailedTransactionMetadata)
                    self.assertEqual(failed, error is not None, (bump, late, result))
                    if failed:
                        self.assertEqual(result.err(), TransactionErrorInstructionError(0, error))
                    meta = result.meta() if failed else result
                    self.assertFalse(any(meta.inner_instructions()))
                    self.assertEqual(vm.get_account(target), Account(10**8, pack("<Q", 5 if failed else 7), pid))
                    self.assertEqual(meta.fee(), 5000)
                    self.assertEqual(vm.get_balance(payer.pubkey()), 10**8 - 5000)
                    costs.append(meta.compute_units_consumed())
                self.assertLess(costs[1], costs[0])
        self.assertEqual(seen, {False, True})
