"""Signed governance histories and external record expectations."""
from importlib.util import find_spec
from unittest.mock import patch
import unittest


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class Governance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scale.matrix.governance import measure
        cls.report = measure()
        cls.rows = {(r["label"], r["step"]): r for r in cls.report["cases"]}

    def test_profiles_and_coverage(self):
        from scale.matrix.governance import summary
        self.assertEqual(len(self.report["cases"]), 50)
        self.assertEqual(len(self.rows), 50)
        self.assertEqual(sum(not row["error"] for row in self.rows.values()), 23)
        self.assertIn("4 multi-instruction rollbacks", summary(self.report))
        builds = self.report["builds"]
        self.assertLess(builds["combined"]["elf_bytes"], builds["control"]["elf_bytes"])
        for row in self.rows.values():
            self.assertGreater(row["fee"], 0)
            self.assertLessEqual(row["cu"]["combined"], row["cu"]["control"])
            if row["error"] is not None:
                self.assertEqual(row["initial_sha256"], row["final_sha256"])

    def test_rounding_and_decision(self):
        for label, step, status, required in (
                ("threshold 2", 3, 1, 51), ("below ceiling", 1, 2, 51),
                ("tie", 1, 2, 40), ("wide numerator", 1, 1, 2**64-1),
                ("empty turnout", 0, 2, 51)):
            row = self.rows[label, step]
            self.assertEqual((row["status"], row["required"]), (status, required))
        committed = self.rows["threshold 2", 3]["final_sha256"]
        for step in range(4, 7):
            self.assertEqual(self.rows["threshold 2", step]["final_sha256"], committed)

    def test_failed_finalize_rolls_back_only_its_transaction(self):
        first, rejected, final = (self.rows["finalize rollback", i] for i in range(3))
        self.assertEqual((rejected["instructions"], rejected["error"]), (2, 6411))
        self.assertEqual(first["final_sha256"], rejected["final_sha256"])
        self.assertEqual(rejected["final_sha256"], final["initial_sha256"])
        self.assertEqual((rejected["status"], final["status"]), (0, 1))
        self.assertEqual(self.rows["revision overflow after writes", 0]["error"], 11)

    def test_frame_check_includes_inactive_ballot_padding(self):
        from scale.matrix import governance as gov
        image = gov.build()[0]["combined"]
        expected = gov.transition

        def wrong(*args):
            state, votes = expected(*args)
            key = gov.ballot(1)
            state[key] = state[key][:-1] + b"?"
            return state, votes

        with patch.object(gov, "transition", wrong):
            with self.assertRaisesRegex(ValueError, "unexpected write"):
                next(gov.replay(next(gov.histories()), image))
