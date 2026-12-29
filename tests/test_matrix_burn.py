"""Workload 22 companion. Check independent classic SPL receipts, including rollback."""
from importlib.util import find_spec
import unittest
from unittest.mock import patch


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class BurnChecked(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scale.matrix.token_burn import measure
        cls.report = measure()
        cls.rows = {r["label"]: r for r in cls.report["cases"]}

    def test_three_accounts_and_profiles(self):
        from scale.matrix.token_burn import summary
        self.assertEqual(len(self.report["cases"]), 30)
        self.assertEqual(len(self.rows), 30)
        self.assertEqual(len({(r["initial_sha256"], r["rootbit_tx_sha256"])
                              for r in self.rows.values()}), 30)
        self.assertEqual(sum(r["error"] is None for r in self.rows.values()), 12)
        self.assertIn("4 late rollbacks", summary(self.report))
        builds = self.report["builds"]
        self.assertEqual(set(builds), {"control", "scan", "combined"})
        self.assertLess(builds["combined"]["elf_bytes"], builds["control"]["elf_bytes"])
        for row in self.rows.values():
            costs = row["profiles"]
            self.assertEqual(costs["control"] - costs["scan"], 6 * row["instructions"])
            self.assertLessEqual(costs["combined"], costs["control"])
            self.assertGreater(min(row["fee"], row["spl_cu"], *costs.values()), 0)

    def test_subtraction_and_delegation(self):
        rows = self.rows
        self.assertEqual(rows["three burns"]["state_sha256"], rows["all held"]["state_sha256"])
        self.assertEqual(rows["delegate exhausted"]["state_sha256"],
                         rows["delegate exhausted in two calls"]["state_sha256"])
        for label in ("zero", "delegate zero"):
            self.assertEqual(rows[label]["state_sha256"], rows[label]["initial_sha256"])
        for label in ("clear zero grant", "delegate partial", "maximum"):
            self.assertNotEqual(rows[label]["state_sha256"], rows[label]["initial_sha256"])

    def test_rejection_precedence_and_late_rollback(self):
        for label, error in (("mint uninitialized before frozen", "UninitializedAccount"),
                             ("frozen before native", 17), ("native before balance", 10),
                             ("balance before mint", 1), ("mint before precision", 3),
                             ("precision before owner", 18), ("owner before signature", 4),
                             ("unsigned delegate before grant", "MissingRequiredSignature")):
            self.assertEqual(self.rows[label]["error"], error)
        for label, ix, error in (("late overdraw", 1, 1), ("late precision", 1, 18),
                                 ("late allowance", 1, 1), ("late revoked authority", 2, 4)):
            r = self.rows[label]
            self.assertEqual((r["instruction"], r["error"]), (ix, error))
        for r in self.rows.values():
            if r["error"] is not None:
                self.assertEqual(r["initial_sha256"], r["state_sha256"])
                self.assertIsNotNone(r["first_error"])

    def test_reference_and_expected_result_are_mandatory(self):
        from scale.matrix import token_burn as burn
        self.assertNotIn(self.report["local_guard"], self.rows)
        with self.assertRaisesRegex(ValueError, "inconsistent supply"):
            burn.replay(burn.Case("bad input", supply=0), None)
        with patch.object(burn, "REFERENCE_SHA", "0"*64), self.assertRaisesRegex(ValueError, "SPL Token ELF"):
            burn.replay(burn.Case("wrong program"), None)
        with self.assertRaisesRegex(ValueError, "wrong error"):
            burn.replay(burn.Case("wrong error", error=4), None)
