"""Preflight changes a budget only when observable effects can be preserved."""
from struct import pack
import unittest

from rb.compiler import Compiler
from rb.language import Program
from rb import ir
from scale.budget_compat import compare_limits, Plan

try:
    from solders.account import Account
    from solders.compute_budget import set_compute_unit_limit
    from solders.instruction import Instruction, AccountMeta
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


class Budget(unittest.TestCase):
    def test_never_relabel_disagreements(self):
        def receipt(error=None, cu=200000, state=1, cpi=(), tx=b"A", fee=1):
            return state, error, (cpi, tx, fee), cu

        abort = receipt("ProgramFailedToComplete")
        ok = receipt(cu=120000)
        self.assertEqual(compare_limits(lambda _: ok, lambda _: ok), Plan("equal"))
        self.assertEqual(compare_limits(lambda _: abort, lambda _: abort), Plan("same rejection"))
        for bad in (receipt("Custom(11)"), receipt("ProgramFailedToComplete", cu=100),
                    receipt(state=0), receipt(cpi=(77,))):
            self.assertEqual(compare_limits(lambda _: bad, lambda _: ok), Plan("different"))
        for bad in (receipt(tx=b"B"), receipt(fee=2)):
            with self.assertRaises(ValueError):
                compare_limits(lambda _: ok, lambda _: bad)
        for drift in (receipt(state=7), receipt(cpi=(8,)), receipt(fee=9), receipt("Custom(5)")):
            for after_max in (True, False):
                def replay(limit, start):
                    if limit is None:
                        return start
                    return ok if after_max and limit == 1400000 else drift

                decision = compare_limits(lambda n: replay(n, abort), lambda n: replay(n, ok))
                self.assertEqual(decision, Plan("blocked"))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_inventory(self):
        # A warehouse counts the same stock from either an explicit set
        # of bins or a running total maintained by the caller.
        def build(body):
            src = """program stock
checked integers
input units:u64
account store mut owned bins:u64[6] total:u64 free:u64
""" + body + """
store.free = units - used
accept
"""
            return Compiler(Program(ir.encode(src))).build()[0]

        slow = build("var used:u64 = 0\nfor i in 0..6\n    used = used + store.bins[i]\ndone")
        fast = build("let used:u64 = store.total")

        def simulate(elf, limit, total=21):
            vm = LiteSVM()
            pid, store = (Pubkey.from_bytes(bytes([k]) * 32) for k in (33, 34))
            payer = Keypair.from_seed(bytes([11]) * 32)
            vm.add_program(pid, elf)
            vm.airdrop(payer.pubkey(), 10**9)
            data = pack("<8Q", 1, 2, 3, 4, 5, 6, total, 0)
            vm.set_account(store, Account(10**8, data, pid))
            ix = Instruction(pid, pack("<Q", 50), [AccountMeta(store, False, True)])
            tx = Transaction.new_signed_with_payer([set_compute_unit_limit(limit), ix],
                                                   payer.pubkey(), [payer], vm.latest_blockhash())
            result = vm.send_transaction(tx)
            err = str(result.err()) if isinstance(result, FailedTransactionMetadata) else None
            meta = result.meta() if err else result
            return (vm.get_account(store), err, (meta.inner_instructions(), bytes(tx), meta.fee()),
                    meta.compute_units_consumed())

        a, b = (simulate(binary, 200000) for binary in (slow, fast))
        self.assertEqual(a[:3], b[:3])
        self.assertIsNone(a[1])
        self.assertGreater(a[3], b[3])
        limit = (a[3] + b[3]) // 2
        for first, second in ((fast, slow), (slow, fast)):
            for total, decision in ((21, "rebuild"), (20, "blocked")):
                plan = compare_limits(lambda n: simulate(first, n, total),
                                      lambda n: simulate(second, n, total), limit=limit)
                self.assertEqual(plan.action, decision)
                if plan.limit:
                    self.assertGreater(plan.limit, limit)
                    one, two = (simulate(e, plan.limit) for e in (slow, fast))
                    self.assertIsNone(one[1])
                    self.assertEqual(one[:3], two[:3])
