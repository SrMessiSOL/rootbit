"""Preserve the strict denominator when comparing extended selector sets."""
import unittest
from scale.matrix.lean_profiles import comparison, single


class CostCohorts(unittest.TestCase):
    def test_partial_trade_and_error_cohorts(self):
        rows = [dict(label="fill", tags=[11], group="commit", strict=True, system_create=False,
                     owner_cu=72, lean_cu=64),
                dict(label="unknown", tags=[255], group="rollback", strict=True, system_create=False,
                     owner_cu=32, lean_cu=55),
                dict(label="absent", tags=[11], group="absent", strict=False, system_create=False,
                     owner_cu=80, lean_cu=65)]
        costs = [70, 34, 50]
        report = comparison(rows, costs, (11, 19, 26))
        self.assertEqual(report["strict"], dict(cases=2, rootbit=104, lean=119, higher=1, excess=6))
        self.assertEqual(report["change"]["delta"], -30)
        self.assertEqual(report["higher"], [dict(label="unknown", tags=[255], delta=2)])
        self.assertEqual(single(rows, costs, 11)["cases"], 1)
        for bad in ([73, 34, 20], [70, 34, 81], [70, 34]):
            with self.assertRaises(ValueError):
                comparison(rows, bad, (11, 19, 26))
        with self.assertRaises(ValueError):
            comparison(rows, costs, (11, 19, 26, 255))
