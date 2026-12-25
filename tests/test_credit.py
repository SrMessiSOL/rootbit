"""Independent packed records and instruction bytes, without the generated SDK."""
import importlib.util
import json
from struct import pack
import unittest

from experiments.contracts.actions import build
from experiments.contracts.credit import actions


@unittest.skipUnless(importlib.util.find_spec("solders"), "needs solders")
class Credit(unittest.TestCase):
    def test_ledger(self):
        exercise(False)
        size, costs = exercise(True)
        # Compare with the original PR head b191c35 on the same ledger.
        self.assertLessEqual(size, 14072)
        budgets = {1: 242, 2: 546, 3: 349, 4: 217}
        self.assertEqual(costs.keys(), budgets.keys())
        for tag, budget in budgets.items():
            self.assertLessEqual(costs[tag], budget, tag)


def exercise(optimize):
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata

    elf, _ = build(actions, optimize)
    vm = LiteSVM().with_transaction_history(0)
    pid, pool, line, wallet, fees = [Pubkey.new_unique() for _ in range(5)]
    payer, admin, borrower = Keypair(), Keypair(), Keypair()
    vm.add_program(pid, elf)
    for who in payer, admin, borrower:
        vm.set_account(who.pubkey(), Account(10**9, b"", Pubkey.default()))

    # Model principal as cumulative draws less repayments and track fees separately.
    drawn = paid = charges = last = ceiling = 0
    costs = {}

    def records():
        debt = drawn - paid
        data = [
            bytes(admin.pubkey()) + pack("<QQ", 20000 - debt, 125),
            bytes(pool) + bytes(borrower.pubkey()) + pack("<QQQB", ceiling, debt, last, bool(ceiling)),
            bytes(borrower.pubkey()) + pack("<Q", 100 + debt - charges),
            bytes(pool) + pack("<Q", charges),
        ]
        return {k: Account(10**7, d, pid) for k, d in zip((pool, line, wallet, fees), data)}

    for key, account in records().items():
        vm.set_account(key, account)

    def run(tag, value=None, status=0, actor=None, sign=True, writable=True):
        nonlocal drawn, paid, charges, last, ceiling
        managing = tag in (1, 4)
        actor = actor or (admin if managing else borrower)
        metas = [AccountMeta(pool, False, not managing), AccountMeta(line, False, True)]
        if not managing:
            metas.append(AccountMeta(wallet, False, True))
        if tag == 2:
            metas.append(AccountMeta(fees, False, writable))
        metas.append(AccountMeta(actor.pubkey(), sign, False))
        data = bytes([tag]) + (b"" if value is None else pack("<Q", value))
        signers = [payer, actor] if sign else [payer]
        tx = Transaction.new_signed_with_payer([Instruction(pid, data, metas)],
                                               payer.pubkey(), signers, vm.latest_blockhash())
        before = {k: vm.get_account(k) for k in records()}
        result = vm.send_transaction(tx)
        err = json.loads(result.err().to_json()) if isinstance(result, FailedTransactionMetadata) else None
        if err != ([0, status] if status else None):
            raise AssertionError((tag, value, status, err))
        if not status:
            costs.setdefault(tag, []).append(result.compute_units_consumed())
            if tag == 1:
                ceiling = value
            elif tag == 2:
                drawn += value
                last = value // 80  # 125 basis points, rounded down
                charges += last
            elif tag == 3:
                paid += value
            else:
                ceiling = 0
        for k, expected in (before if status else records()).items():
            if vm.get_account(k) != expected:
                raise AssertionError((tag, value, k, expected, vm.get_account(k)))

    run(2, 1, 224)
    run(1, 5000, 221, actor=borrower)
    run(1, 10**12 + 1, 228)
    run(1, 5000)
    run(1, 5000, 226)
    run(2, 1000, 3, sign=False)
    run(2, 1000, 4, writable=False)
    run(2, 1000, 222, actor=admin)
    run(2, 0, 225)
    run(2, 4081)
    run(4, status=227)
    run(2, 920, 230)
    run(3, 4082, 231)
    run(3, 1000)
    run(2, 1919)
    run(3, 5000)
    run(4)
    run(1, 30000)
    run(2, 20001, 11)
    # Late overflow after writes to pool, line and fee ledger must roll back.
    original = vm.get_account(wallet)
    vm.set_account(wallet, Account(10**7, bytes(borrower.pubkey()) + b"\xff" * 8, pid))
    run(2, 1000, 11)
    vm.set_account(wallet, original)
    run(2, 79)
    run(3, 79)
    run(4)
    return len(elf), {tag: max(samples) for tag, samples in costs.items()}


if __name__ == "__main__":
    for optimized in (False, True):
        print(optimized, exercise(optimized))
