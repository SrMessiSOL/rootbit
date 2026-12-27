"""The runtime must validate the write requested by a terminal checked transfer."""
from struct import pack
import unittest

from rb.dispatch import bundle

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.token import ID as TOKEN
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import (
        InstructionErrorCustom, InstructionErrorFieldless, TransactionErrorInstructionError,
    )
except ImportError:
    LiteSVM = None


CALL = "invoke(bank,[write(left),read(asset),write(right),sign(user)],[u8(12),u64(qty),u8(6)])"
SOURCE = f"""program settle_receipt
checked integers
input tag:u8 qty:u64
account user signer
account receipt owned mut amount:u64
account left mut
account asset
account right mut
callee bank "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
require qty > 0 else 29
receipt.amount = qty
{CALL}
accept
"""


def compile_transfer(source=SOURCE, names=("left", "right"), **opts):
    return bundle([(70, source)], decode_first=True,
                  runtime_cpi_writes={source: names}, **opts)


class CpiWrites(unittest.TestCase):
    def test_policy_rejections(self):
        for names in ((), None, "left", ("missing",), ("right", "right"), ("receipt",), ("user",), ("asset",)):
            with self.subTest(names=names), self.assertRaises(ValueError):
                compile_transfer(names=names)
        for before, after in (
            ("left mut", "left mut owned"),
            ("right mut", "right mut signer"),
            ("right mut", "right mut token"),
            ("left mut", "left mut bytes:u64"),
            ("u8(12)", "u8(15)"),
            ("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"),
            ("write(left)", "read(left)"),
            (CALL, CALL + "\n" + CALL),
            (CALL, "if qty > 5\n" + CALL + "\nend"),
            (CALL, ""),
            ("accept", "require qty > 2 else 28\naccept"),
        ):
            with self.subTest(after=after), self.assertRaises(ValueError):
                compile_transfer(SOURCE.replace(before, after))
        with self.assertRaises(ValueError):
            compile_transfer(handler_errors={SOURCE: {"mut.right": 27}})
        with self.assertRaises(ValueError):
            bundle([(70, SOURCE)], decode_first=True, runtime_cpi_writes={"unknown": ("left",)})

    @unittest.skipUnless(LiteSVM, "requires solders")
    def test_runtime_change_is_local_to_selected_roles(self):
        base = bundle([(70, SOURCE)], decode_first=True, errors={"mut.right": 27, "mut.left": 28})
        one = compile_transfer(names=("right",), errors={"mut.left": 28})
        both = compile_transfer(register_alloc=True, typed_ranges=True)
        self.assertEqual(base, bundle([(70, SOURCE)], decode_first=True,
                                     errors={"mut.right": 27, "mut.left": 28}, runtime_cpi_writes={}))
        runtime = InstructionErrorFieldless.PrivilegeEscalation
        for image, left, right in [(base, InstructionErrorCustom(28), InstructionErrorCustom(27)),
                                   (one, InstructionErrorCustom(28), runtime),
                                   (both, runtime, runtime)]:
            self.exercise(image, None, 3, None)
            self.exercise(image, "left", 3, left)
            self.exercise(image, "right", 3, right)
        self.exercise(both, "left", 0, InstructionErrorCustom(29))

    def exercise(self, image, locked, qty, error):
        program, left, right, asset, receipt = [Pubkey.from_bytes(bytes([i])*32) for i in range(65, 70)]
        user = Keypair.from_seed(bytes([70])*32)
        key = user.pubkey()
        vm = LiteSVM()
        vm.add_program(program, image)
        vm.airdrop(key, 10**9)
        vm.set_account(receipt, Account(10**8, bytes(8), program))
        vm.set_account(asset, Account(10**8, bytes(36) + pack("<QBB", 10, 6, 1) + bytes(36), TOKEN))

        def balance(n):
            raw = bytes(asset) + bytes(key) + pack("<Q", n) + bytes(36) + b"\x01" + bytes(56)
            return Account(10**8, raw, TOKEN)

        vm.set_account(left, balance(10))
        vm.set_account(right, balance(0))
        roles = [AccountMeta(key, True, False), AccountMeta(receipt, False, True),
                 AccountMeta(left, False, locked != "left"), AccountMeta(asset, False, False),
                 AccountMeta(right, False, locked != "right"), AccountMeta(TOKEN, False, False)]
        tx = Transaction.new_signed_with_payer([Instruction(program, pack("<BQ", 70, qty), roles)],
                                               key, [user], vm.latest_blockhash())
        expected = {k: vm.get_account(k) for k in tx.message.account_keys}
        result = vm.send_transaction(tx)
        if error is None:
            self.assertNotIsInstance(result, FailedTransactionMetadata, str(result))
            expected[receipt] = Account(10**8, pack("<Q", qty), program)
            expected[left], expected[right] = balance(10 - qty), balance(qty)
        else:
            self.assertIsInstance(result, FailedTransactionMetadata)
            self.assertEqual(result.err(), TransactionErrorInstructionError(0, error))
        expected[key] = Account(10**9 - 5000, b"", Pubkey.default())
        self.assertEqual({k: vm.get_account(k) for k in expected}, expected)
