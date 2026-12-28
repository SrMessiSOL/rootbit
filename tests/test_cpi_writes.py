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

    @unittest.skipUnless(LiteSVM, "requires solders")
    def test_linked_roles_keep_entry_checks_and_abort_prior_writes(self):
        # A different selector writes a local receipt before attempting
        # settlement. It observes the chosen token account as context.
        begin = """program prepare
checked integers
input tag:u8
account user signer
account receipt mut owned amount:u64
account context
require load64(receipt,0) == 0 else 41
receipt.amount = 99
accept
"""
        other = SOURCE.replace("settle_receipt", "entry_settle")
        routes = [(70, SOURCE), (71, begin), (72, other)]
        opts = dict(decode_first=True, compact_scan=True, typed_ranges=True, register_alloc=True,
                    runtime_cpi_writes={SOURCE: ("left", "right")},
                    errors={"mut.left": 28, "mut.right": 27, "mut.receipt": 30})
        image = bundle(routes, **opts)
        from tools.check_bundle import check_bundle
        check_bundle(routes, image, reads=True, **opts)
        for locked, entry_error in (("left", 28), ("right", 27)):
            self.exercise(image, locked, 3, InstructionErrorFieldless.PrivilegeEscalation, prior="observe")
            self.exercise(image, locked, 0, InstructionErrorCustom(29), prior="observe")
            self.exercise(image, locked, 3, InstructionErrorCustom(entry_error), tag=72, prior="observe")
            self.exercise(image, locked, 3, None, prior="grant")
        self.exercise(image, "receipt", 3, InstructionErrorCustom(30))

    def exercise(self, image, locked, qty, error, *, tag=70, prior=None):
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
        roles = [AccountMeta(key, True, False), AccountMeta(receipt, False, locked != "receipt"),
                 AccountMeta(left, False, locked != "left"), AccountMeta(asset, False, False),
                 AccountMeta(right, False, locked != "right"), AccountMeta(TOKEN, False, False)]
        calls = []
        if prior:
            context = left if locked == "left" else right
            calls.append(Instruction(program, bytes([71]), [*roles[:2], AccountMeta(context, False, prior == "grant")]))
        calls.append(Instruction(program, pack("<BQ", tag, qty), roles))
        tx = Transaction.new_signed_with_payer(calls, key, [user], vm.latest_blockhash())
        expected = {k: vm.get_account(k) for k in tx.message.account_keys}
        result = vm.send_transaction(tx)
        if error is None:
            self.assertNotIsInstance(result, FailedTransactionMetadata, str(result))
            expected[receipt] = Account(10**8, pack("<Q", qty), program)
            expected[left], expected[right] = balance(10 - qty), balance(qty)
        else:
            self.assertIsInstance(result, FailedTransactionMetadata)
            self.assertEqual(result.err(), TransactionErrorInstructionError(len(calls)-1, error))
        expected[key] = Account(10**9 - 5000, b"", Pubkey.default())
        self.assertEqual({k: vm.get_account(k) for k in expected}, expected)
