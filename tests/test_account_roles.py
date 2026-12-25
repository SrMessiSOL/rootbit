"""Account roles for a closed, preinitialized points ledger."""
import importlib.util
import json
import unittest
from pathlib import Path

from rb import dev, ir
from rb.compiler import Compiler
from rb.language import Program


def build(optimize):
    source = Path("examples/v24/authorized_move.root").read_text()
    compiler = Compiler(Program(ir.encode(source)), optimize)
    return compiler, compiler.build()[0]


class AccountRoles(unittest.TestCase):
    def test_authority_policy(self):
        for optimize in (False, True):
            compiler, elf = build(optimize)
            # Offline account keys are one-based. The actor occupies slot three.
            for authority, unsigned, amount, status in [
                (3, [], 7, 0), (3, ["actor"], 7, 3),
                (2, [], 7, 200), (3, [], 0, 201),
            ]:
                with self.subTest(optimize=optimize, status=status):
                    dev.simulate(compiler, elf, dict(
                        accounts=dict(source=dict(authority=authority, balance=7),
                                      destination=dict(authority=5, balance=4)),
                        inputs=dict(amount=amount), unsigned=unsigned, status=status,
                        expect={} if status else {"source.balance": 0, "destination.balance": 11}))

    @unittest.skipUnless(importlib.util.find_spec("solders"), "install solders==0.29.0")
    def test_signed_ledger(self):
        for optimize in (False, True):
            _, elf = build(optimize)
            for case, status in [
                ("move", 0), ("unsigned", 3), ("other_signer", 200),
                ("foreign_source", 9), ("foreign_destination", 9),
                ("readonly_source", 4), ("readonly_destination", 4),
                ("same_account", 2), ("insufficient", 11), ("overflow", 11),
            ]:
                with self.subTest(optimize=optimize, case=case):
                    self.run_ledger(elf, case, status)

    def run_ledger(self, elf, case, status):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        vm = LiteSVM()
        pid, src, dst, foreign, recipient = [Pubkey.new_unique() for _ in range(5)]
        payer, authority = Keypair(), Keypair()
        actor = Keypair() if case == "other_signer" else authority
        vm.add_program(pid, elf)
        for wallet in (payer, actor):
            vm.set_account(wallet.pubkey(), Account(10**9, b"", Pubkey.default()))

        # Encode the intended ABI independently of compiler layout metadata.
        def points(key, balance, owner):
            return Account(10**7, bytes(key) + balance.to_bytes(8, "little"), owner)

        before = {
            src: points(authority.pubkey(), 7, foreign if case == "foreign_source" else pid),
            dst: points(recipient, 2**64 - 1 if case == "overflow" else 4,
                        foreign if case == "foreign_destination" else pid),
        }
        for key, account in before.items():
            vm.set_account(key, account)
        before[actor.pubkey()] = vm.get_account(actor.pubkey())
        signed = case != "unsigned"
        amount = 8 if case == "insufficient" else 3
        ix = Instruction(pid, amount.to_bytes(8, "little"), [
            AccountMeta(src, False, case != "readonly_source"),
            AccountMeta(src if case == "same_account" else dst, False, case != "readonly_destination"),
            AccountMeta(actor.pubkey(), signed, False),
        ])
        tx = Transaction.new_signed_with_payer(
            [ix], payer.pubkey(), [payer, actor] if signed else [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        if status:
            self.assertIsInstance(result, FailedTransactionMetadata)
            self.assertEqual(json.loads(result.err().to_json()), [0, status])
        else:
            self.assertNotIsInstance(result, FailedTransactionMetadata, str(result))
            before[src] = points(authority.pubkey(), 4, pid)
            before[dst] = points(recipient, 7, pid)
        for key, expected in before.items():
            self.assertEqual(vm.get_account(key), expected)
