"""Contract for the optional local six-route pool replay.

Cover two durations, small and full pools. Reject recovery before expiry,
an excess withdrawal and reopening after retirement without changing any
stake, credit or reserve. At expiry retain the aggregate floor. Pay each
user's own floor, then release only the excess. Verify the exact failure
code independently from writable account bytes, CPI and transaction fees.
No deployed address or external checkout is needed to run these tests.
"""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scale.matrix import staking_pool as pool


class SixRoutes(unittest.TestCase):
    def test_exact_history_counts(self):
        for phase in (0, 1):
            short = list(pool.history(phase))
            full = list(pool.history(phase, scale=True))
            legacy = list(pool.history(phase, legacy=True))
            self.assertEqual([len(short), len(full), len(legacy)], [21, 5006, 17])
            self.assertEqual([sum(c.reject for c in run) for run in (short, full, legacy)], [5, 2, 2])
            self.assertEqual(Counter(c.tag for c in short if c.reject), {4: 1, 5: 4})
            self.assertEqual({c.tag for c in full}, set(range(6)))
            self.assertEqual(sum(c.tag == 3 for c in full), 1000)
        with self.assertRaises(ValueError):
            list(pool.history(0, legacy=True, scale=True))

    def test_fixture_pin(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            for handler in pool.HANDLERS:
                (path / (handler + ".root")).write_text("unexpected", encoding="utf8")
            (path / "mint.json").write_text("{}", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "source"):
                pool.routes(path)
            with self.assertRaisesRegex(ValueError, "mint"):
                pool.snapshot(path)

    def test_settled_credits_and_retirement(self):
        for phase in (0, 1):
            for legacy, scale in ((True, False), (False, False), (False, True)):
                state = pool.Ledger(phase, legacy)
                payouts = 0
                for call in pool.history(phase, legacy=legacy, scale=scale):
                    if call.reject:
                        before = state.pool_bytes(), state.rewards, state.recovered
                    amount = state.apply(call)
                    if call.reject:
                        self.assertEqual(before, (state.pool_bytes(), state.rewards, state.recovered))
                    elif call.tag == 2 and call.action == 3:
                        payouts += amount
                    elif call.tag == 5:
                        self.assertEqual(state.rewards, state.liability() // pool.DIVISOR)
                        self.assertEqual(state.paused, 2)
                        if call.time == state.expiry:
                            self.assertGreater(state.principal, 0)
                            self.assertGreater(state.rewards, 0)
                self.assertEqual(len(state.pool_bytes()) + 128, 168 if legacy else 184)
                self.assertEqual(state.positions, {})
                self.assertEqual((state.principal, state.rewards, state.liability()), (0, 0, 0))
                self.assertEqual(payouts + state.recovered, state.budget)
                self.assertEqual(sum(b - 10**9 for b in state.balances.values()), payouts)
                if scale:
                    stake = (50_000_000, 250_000_000)[phase]
                    each = stake * (state.expiry - 86400) // pool.DIVISOR
                    self.assertEqual(list(state.balances.values()), [10**9 + each] * 1000)

    def test_one_slower_case_and_non_compute_differences(self):
        receipt = dict(tag=5, action=0, status="Custom(13)", fee=5000, state_sha256="a",
                       tx_sha256="b", cpi_sha256="c", cu=10)
        rows = [pool.compare(dict(control=receipt, candidate=dict(receipt, cu=cost))) for cost in (3, 11)]
        self.assertEqual(pool.totals(rows)["candidate"],
                         dict(cu=14, slower=1, faster=1, worst_increase=1))
        for key in receipt.keys() - {"cu"}:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "receipt"):
                pool.compare(dict(control=receipt, candidate={**receipt, key: "changed"}))
