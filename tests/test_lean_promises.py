"""Keep acceptance conditions, outcomes and sampled costs separate."""
from importlib.util import find_spec
import unittest

from scale.matrix import lean_promises as promises


def boundary():
    for n, side, failure in [(2, 0, None), (2, 1, 1), (2, 2, 1), (3, 0, None), (4, 0, None), (5, 0, 4)]:
        yield dict(quantity=26, cash=3, short_side=side, instructions=n, failure=failure,
                   rootbit_cu=7, lean_cu=5, tx_sha256=str(n), initial_sha256=str(side))


class TradePromises(unittest.TestCase):
    def test_each_optimization_is_measured_on_identical_calls(self):
        stages = [dict(name=name, size=100, sha256="hash", trade_lifecycle=list(boundary()))
                  for name in ("packed", "wide", "clear", "ratios")]
        stages[-1]["trading"] = dict(lifecycle=stages[-1].pop("trade_lifecycle"))
        cases = stages[-1]["trading"]["lifecycle"]
        cases[0]["rootbit_cu"] -= 2
        self.assertEqual(promises.profile_costs(stages)[-1]["cheaper"], 1)
        cases[1]["rootbit_cu"] += 1
        with self.assertRaisesRegex(ValueError, "CU regression"):
            promises.profile_costs(stages)
        cases[1]["rootbit_cu"] -= 1
        cases[-1]["tx_sha256"] = "other"
        with self.assertRaisesRegex(ValueError, "changed trade receipt"):
            promises.profile_costs(stages)

    @unittest.skipUnless(find_spec("z3"), "requires Z3")
    def test_cash_and_lock_implication_is_model_only(self):
        result = promises.prove_balance()
        self.assertEqual(result["scope"], "integer model only")
        self.assertEqual(result["result"], "proved")

    def test_same_order_different_collateral(self):
        series = list(boundary())
        result = promises.lifecycle(series)
        self.assertEqual(result["commits"], dict(count=3, rootbit=21, lean=15, higher=3))
        self.assertEqual(result["rollbacks"], result["commits"])
        self.assertEqual((result["deficits"], result["repeat_close"]), (2, 1))
        for changed in ([], series[:-1], series + series[:1]):
            with self.assertRaises(ValueError):
                promises.lifecycle(changed)

    def test_require_correct_margin_input_and_failure(self):
        for update in (dict(failure=0), dict(failure=None), dict(cash=2), dict(tx_sha256="different"),
                       dict(initial_sha256="0"), dict(lean_cu=0), dict(rootbit_cu=True)):
            series = list(boundary())
            series[1].update(update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                promises.lifecycle(series)

    def test_extra_passed_market_is_distinct_from_extra_work(self):
        rows = [dict(markets=m, requested=w, prior=prior, rootbit_invalid_argument_at=r,
                     lean_invalid_argument_at=l, tx_sha256=str(i))
                for i, (m, w, prior, r, l) in enumerate(((2, 2, False, None, None), (3, 2, False, 0, None),
                                                        (3, 3, True, 1, None), (9, 9, True, 1, 1)))]
        result = promises.wider(rows)
        self.assertEqual(result["cases"], 4)
        self.assertEqual((result["differences"], result["only_two_active"]), (2, 1))
        self.assertEqual([d["index"] for d in result["counterexamples"]], [1, 2])
        rows[2]["rootbit_invalid_argument_at"] = None
        with self.assertRaisesRegex(ValueError, "support changed"):
            promises.wider(rows)

    def test_fixture_commitment_excludes_measurements(self):
        data = dict(lifecycle=list(boundary()), arity=[], oversized=[])
        prior = promises.trading_digest(data)
        data["lifecycle"][0]["rootbit_cu"] += 1
        self.assertEqual(promises.trading_digest(data), prior)
        data["lifecycle"][1]["initial_sha256"] = "other"
        self.assertNotEqual(promises.trading_digest(data), prior)
