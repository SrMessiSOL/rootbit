"""Compare one TransferChecked instruction against classic SPL Token in LiteSVM.

Use four distinct roles, initialized 165-byte accounts, an 82-byte mint
and a single owner. Exclude native balances, delegation, multisig and
extensions. The same keys and wire bytes must give identical balances,
untouched bytes, fees and first errors. A second failing instruction must
undo an earlier transfer. Only the program and account program owners vary.
"""

from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class TokenTransfer(unittest.TestCase):
    def test_signed_classic_program(self):
        from scale.matrix.token_transfer import measure, summary

        report = measure()
        self.assertEqual(set(report["builds"]), {"standard", "compact", "accounts_first"})
        self.assertTrue(all(profile["declarations_cu"] > 0 for profile in report["builds"].values()))
        self.assertTrue(all(c["profiles"].keys() == report["builds"].keys() for c in report["cases"]))
        rows = {c["label"]: c for c in report["cases"]}
        self.assertEqual(len(rows), 13)
        self.assertEqual(sum(c["error"] is None for c in rows.values()), 5)
        self.assertEqual(rows["full"]["state_sha256"], rows["two transfers"]["state_sha256"])
        for label, error in (("late debit failure", 1), ("late precision failure", 18)):
            self.assertEqual(rows[label]["instruction"], 1)
            self.assertEqual(rows[label]["error"], error)
            self.assertEqual(rows[label]["state_sha256"], rows["zero"]["state_sha256"])
        self.assertEqual(rows["missing signature"]["error"], "MissingRequiredSignature")
        self.assertEqual(rows["insufficient before precision"]["error"], 1)
        self.assertTrue(all(min(c["spl_cu"], c["rootbit_cu"], c["fee"]) > 0 for c in rows.values()))
        self.assertIn("classic SPL Token", summary(report))
