"""The legacy replay isolates an application error contract from compiler changes.

The original program must retain Custom(13). Only the two declared recovery
guards in the separate source variant may change the returned error to
InvalidArgument. Never translate a receipt or accept another state, fee or CPI.
"""
import unittest

from scale.matrix.staking_legacy import contract, compare


class LegacyStaking(unittest.TestCase):
    def test_only_two_source_guards_are_replaced(self):
        guards = "require pool.total == 0\nrequire pool.active == 0\n"
        routes = [(0, "init"), (5, guards + "require pool.paused == 1\n")]
        adapted, errors = contract(routes)
        self.assertEqual(adapted[0], routes[0])
        self.assertEqual(adapted[1][1].count("else 16"), 2)
        self.assertEqual(errors, {adapted[1][1]: {"custom.16": "InvalidArgument"}})
        self.assertNotIn("else 16", routes[1][1])
        for changed in ("", guards * 2, guards.replace("total", "shares")):
            with self.assertRaises(ValueError):
                contract([(5, changed)])

    def test_reject_drift(self):
        reference = dict(status="InvalidArgument", tag=5, action=0, state_sha256="a",
                         tx_sha256="b", cpi_sha256="c", fee=5000, cu=810)
        baseline = dict(reference, status="Custom(13)", cu=1752)
        row = compare(baseline, dict(reference, cu=1740), reference)
        self.assertEqual(row["original_error"], "Custom(13)")
        for key in ("fee", "state_sha256", "tx_sha256", "cpi_sha256", "status"):
            with self.assertRaises(ValueError):
                compare(baseline, dict(reference, **{key: "changed"}), reference)
        with self.assertRaises(ValueError):
            compare(reference, reference, reference)
