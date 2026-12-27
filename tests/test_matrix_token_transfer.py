"""Compare one TransferChecked instruction against classic SPL Token in LiteSVM.

Use four distinct roles, 165-byte accounts, an 82-byte mint and one
authority. Exclude native balances, multisig and extensions. The first
13 signed cases keep the original owner-only baseline. Frozen source or
destination must reject before balance, mint, precision or signer checks.
Only the acting delegate spends its allowance. Full use revokes that
delegate. A later failure restores balances and delegation, including
every untouched byte. The same keys and wire bytes must give identical balances,
untouched bytes, fees and first errors. A second failing instruction must
undo an earlier transfer. Only the program and account program owners vary.
"""

from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class TokenTransfer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scale.matrix.token_transfer import measure
        cls.report = measure()

    def test_signed_classic_program(self):
        from scale.matrix.token_transfer import baseline_cases, cases, summary

        report = self.report
        self.assertEqual(set(report["builds"]), {"standard", "compact", "compact_scan", "accounts_first"})
        compact, scan = (report["builds"][key] for key in ("compact", "compact_scan"))
        self.assertEqual(compact["declarations_cu"] - scan["declarations_cu"], 8)
        self.assertEqual(compact["elf_bytes"] - scan["elf_bytes"], 16)
        for row in report["cases"]:
            costs = row["profiles"]
            self.assertEqual(costs["compact"] - costs["compact_scan"], 8 * row["instructions"])
        self.assertTrue(all(profile["declarations_cu"] > 0 for profile in report["builds"].values()))
        self.assertTrue(all(c["profiles"].keys() == report["builds"].keys() for c in report["cases"]))
        self.assertEqual([c["label"] for c in report["cases"]], [c[0] for c in cases()])
        rows = {c["label"]: c for c in report["cases"] if c["group"] == "baseline"}
        self.assertEqual(list(rows), [c[0] for c in baseline_cases()])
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

    def test_frozen_precedence_and_rollback(self):
        rows = [c for c in self.report["cases"] if c["group"] == "frozen"]
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(c["error"] == 17 and c["instruction"] == 0 for c in rows))
        for c in self.report["cases"]:
            if c["error"] is not None:
                self.assertEqual(c["state_sha256"], c["initial_sha256"], c["label"])

    def test_delegate_exhaustion_and_atomicity(self):
        rows = {c["label"]: c for c in self.report["cases"] if c["group"] == "delegated"}
        self.assertEqual(len(rows), 14)
        self.assertEqual(sum(c["error"] is None for c in rows.values()), 6)
        self.assertEqual(rows["exhaust allowance"]["state_sha256"], rows["exhaust in two calls"]["state_sha256"])
        zero = rows["zero keeps allowance"]
        self.assertEqual(zero["initial_sha256"], zero["state_sha256"])
        exhausted = rows["zero exhausts zero allowance"]
        self.assertNotEqual(exhausted["initial_sha256"], exhausted["state_sha256"])
        self.assertEqual(rows["signature before allowance"]["error"], "MissingRequiredSignature")
        self.assertEqual(rows["precision before allowance"]["error"], 18)
        self.assertEqual(rows["frozen before allowance"]["error"], 17)
        for label, error in (("late allowance failure", 1), ("revoked on second call", 4)):
            self.assertEqual((rows[label]["instruction"], rows[label]["error"]), (1, error))
