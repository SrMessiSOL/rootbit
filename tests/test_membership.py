"""Membership contract. Expected wire values are independent of the frontend."""
import importlib.util
import json
import unittest
from pathlib import Path

from rb import dev, ir
from rb.compiler import Compiler
from rb.language import Program


def build(optimize):
    source = Path("examples/v24/membership.root").read_text()
    compiler = Compiler(Program(ir.encode(source)), optimize)
    return compiler, compiler.build()[0]


class Membership(unittest.TestCase):
    def test_policy(self):
        # Offline keys are registry=1, membership=2 and actor=3.
        for optimize in (False, True):
            compiler, elf = build(optimize)

            def check(action, state, status, *, admin=3, holder=4, link=1,
                      registry_kind=1, member_kind=2, signed=True, after=None):
                with self.subTest(optimize=optimize, action=action, state=state, status=status,
                                  registry_kind=registry_kind, member_kind=member_kind):
                    dev.simulate(compiler, elf, dict(
                        inputs=dict(action=action), status=status,
                        unsigned=[] if signed else ["actor"],
                        accounts=dict(
                            registry=dict(kind=registry_kind, reserved=0, administrator=admin, padding=0),
                            membership=dict(kind=member_kind, state=state, holder=holder, registry_key=link)),
                        expect={} if status else {"membership.state": after}))

            check(1, 0, 0, after=1)
            check(2, 1, 0, admin=4, holder=3, after=2)
            check(1, 0, 202, admin=4, holder=3)
            check(2, 1, 202)
            check(1, 0, 3, signed=False)
            check(1, 0, 200, registry_kind=2)
            check(1, 0, 200, member_kind=1)
            check(1, 0, 201, link=5)
            for state in (1, 2, 255):
                check(1, state, 203)
            for state in (0, 2, 255):
                check(2, state, 203, admin=4, holder=3)
            for action in (0, 255):
                check(action, 0, 204)

    @unittest.skipUnless(importlib.util.find_spec("solders"), "install solders==0.29.0")
    def test_signed_transitions(self):
        for optimize in (False, True):
            with self.subTest(optimize=optimize):
                self.run_sequence(build(optimize)[1])

    def run_sequence(self, elf):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        vm = LiteSVM()
        pid, registry, member, other = [Pubkey.new_unique() for _ in range(4)]
        payer, admin, holder = Keypair(), Keypair(), Keypair()
        vm.add_program(pid, elf)
        for wallet in (payer, admin, holder):
            vm.set_account(wallet.pubkey(), Account(10**9, b"", Pubkey.default()))
        record = Account(10**7, bytes([1, 0]) + bytes(admin.pubkey()) + bytes(32), pid)
        vm.set_account(registry, record)
        vm.set_account(other, record)

        def membership(state):
            return Account(10**7, bytes([2, state]) + bytes(holder.pubkey()) + bytes(registry), pid)

        vm.set_account(member, membership(0))

        def apply(action, actor, status, *, reg=registry, target=member, writable=True, after=None):
            vm.expire_blockhash()
            expected = {k: vm.get_account(k) for k in (registry, other, member, admin.pubkey(), holder.pubkey())}
            ix = Instruction(pid, bytes([action]), [
                AccountMeta(reg, False, False), AccountMeta(target, False, writable),
                AccountMeta(actor.pubkey(), True, False)])
            tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer, actor], vm.latest_blockhash())
            result = vm.send_transaction(tx)
            if status:
                self.assertIsInstance(result, FailedTransactionMetadata)
                self.assertEqual(json.loads(result.err().to_json()), [0, status])
            else:
                self.assertNotIsInstance(result, FailedTransactionMetadata, str(result))
                expected[member] = membership(after)
            for key, account in expected.items():
                self.assertEqual(vm.get_account(key), account)

        foreign = Pubkey.new_unique()
        for key in (registry, member):
            original = vm.get_account(key)
            vm.set_account(key, Account(original.lamports, original.data, foreign))
            apply(1, admin, 9)
            vm.set_account(key, original)
        apply(1, admin, 2, target=registry)
        apply(1, admin, 4, writable=False)
        apply(1, admin, 200, target=other)
        apply(1, admin, 201, reg=other)
        apply(1, holder, 202)
        apply(1, admin, 0, after=1)
        apply(1, admin, 203)
        apply(2, admin, 202)
        apply(2, holder, 0, after=2)
        apply(1, admin, 203)
