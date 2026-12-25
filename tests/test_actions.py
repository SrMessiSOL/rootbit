import json
import unittest
from dataclasses import replace
from pathlib import Path
import shutil
import tempfile
import importlib.util

from experiments.contracts.actions import Access, build
from experiments.contracts.orders import actions


class Orders(unittest.TestCase):
    def test_read_only_body(self):
        reserve = actions[0]
        shop, order, buyer = reserve.roles
        with self.assertRaisesRegex(ValueError, "writable"):
            build([replace(reserve, roles=(replace(shop, access=Access.READ), order, buyer))])
        with self.assertRaises(ValueError):
            build([reserve, replace(actions[1], tag=10)])

    @unittest.skipUnless(importlib.util.find_spec("solders"), "needs solders")
    def test_transitions(self):
        for optimize in (False, True):
            with self.subTest(optimize=optimize):
                probe = replace(actions[-1], tag=15, name="empty", params=(),
                                body="require order.phase == 0 else 221")
                elf = build(actions, optimize)[0]
                costs = self.sequence(elf, False)
                if optimize:
                    # Same successful paths as the pre-IR baseline (158fbe8).
                    self.assertLessEqual(len(elf), 4952)
                    budgets = {10: 141, 11: 130, 12: 141, 13: 132, 14: 52}
                    self.assertEqual(costs.keys(), budgets.keys())
                    for tag, budget in budgets.items():
                        self.assertLessEqual(costs[tag], budget, tag)
                self.sequence(build((*actions, probe), optimize)[0], True)

    def sequence(self, program, mixed):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from struct import pack

        costs = {}
        vm = LiteSVM()
        pid, shop, order, other = [Pubkey.new_unique() for _ in range(4)]
        vm.add_program(pid, program)
        payer, buyer, manager = Keypair(), Keypair(), Keypair()
        for key in (payer, buyer, manager):
            vm.set_account(key.pubkey(), Account(10**9, b"", Pubkey.default()))

        def inventory(stock, price=7):
            return Account(10**7, bytes(manager.pubkey()) + pack("<QQ", stock, price), pid)

        def record(phase):
            units = 3 if phase in (1, 2, 4) else 0
            return Account(10**7, bytes(buyer.pubkey()) + (bytes(shop) if phase else bytes(32))
                           + pack("<QQB", units, units * 7, phase), pid)

        vm.set_account(other, inventory(10))
        vm.set_account(order, record(0))
        vm.set_account(shop, inventory(10))

        def run(tag, value, status=0, *, actor=buyer, src=shop, write=None, signed=True, phase=None):
            vm.expire_blockhash()
            before = {key: vm.get_account(key) for key in (order, shop, other, buyer.pubkey(), manager.pubkey())}
            signers = [payer]
            if tag in (14, 15):
                data = bytes([tag]) + value if isinstance(value, bytes) else bytes([tag, value])
                metas = [AccountMeta(order, False, False)]
            else:
                data = pack("<BQ", tag, value)
                metas = [AccountMeta(src, False, tag in (10, 12) if write is None else write),
                         AccountMeta(order, False, True), AccountMeta(actor.pubkey(), signed, False)]
                if signed:
                    signers.append(actor)
            tx = Transaction.new_signed_with_payer(
                [Instruction(pid, data, metas)], payer.pubkey(), signers, vm.latest_blockhash())
            result = vm.send_transaction(tx)
            if status:
                self.assertIsInstance(result, FailedTransactionMetadata, str(result))
                self.assertEqual(json.loads(result.err().to_json()), [0, status])
            else:
                self.assertNotIsInstance(result, FailedTransactionMetadata, str(result))
                costs[tag] = max(costs.get(tag, 0), result.compute_units_consumed())
                if phase is not None:
                    before[order] = record(phase)
                    before[shop] = inventory(10 if phase == 3 else 7)
            for key, expected in before.items():
                self.assertEqual(vm.get_account(key), expected)

        if mixed:
            run(15, b'')
            run(15, 0, 211)
            run(15, b'abc', 8)
            run(14, b'', 211)
        run(14, 0)
        run(10, 3, 3, signed=False)
        run(10, 3, 4, write=False)
        run(10, 3, 220, actor=manager)
        run(10, 0, 222)
        run(10, 11, 11)
        vm.set_account(shop, inventory(10, 2**64 - 1))
        run(10, 3, 11)
        vm.set_account(shop, inventory(10))
        run(10, 3, phase=1)
        run(10, 3, 221)
        run(11, 3, 223, src=other, actor=manager)
        run(11, 3, 220)
        run(11, 4, 222, actor=manager)
        run(12, 3, phase=3)
        run(12, 3, 221)
        run(14, 3)
        vm.set_account(order, record(0))
        run(10, 3, phase=1)
        run(11, 3, actor=manager, phase=2)
        run(12, 3, 221)
        run(13, 3, actor=manager, phase=4)
        run(13, 3, 221, actor=manager)
        run(14, 4)
        run(14, 1, 221)
        run(255, 0, 211)
        return costs

    @unittest.skipUnless(shutil.which("node") and shutil.which("rustc"), "needs node and rustc")
    def test_order_plans(self):
        from experiments.contracts.check_clients import compare, ORDERS
        with tempfile.TemporaryDirectory() as folder:
            compare(Path(folder).resolve(), actions, ORDERS, None)
