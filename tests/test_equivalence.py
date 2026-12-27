"""Guard case pairing and the distinction between archived and replayed builds."""
import unittest
from importlib.util import find_spec
from unittest.mock import Mock


@unittest.skipUnless(find_spec("solders"), "finance replay requires solders")
class FinanceEquivalence(unittest.TestCase):
    def test_paired_smoke(self):
        from scale.matrix.equivalence import equivalent, markdown, SAMPLE_SHA
        report = equivalent()
        self.assertEqual(report["inputs_sha256"], SAMPLE_SHA)
        self.assertNotEqual(report["inputs_sha256"], report["archive_inputs_sha256"])
        self.assertEqual(set(report["live"]), {"rootbit", "legacy", "control", "current"})
        self.assertEqual(len(report["historical"]), 12)
        self.assertEqual(report["live"]["rootbit"]["aggregate"],
                         report["historical"]["rootbit"]["aggregate"])
        self.assertEqual(report["live"]["current"]["aggregate"]["ties"], 28)
        for key in ("control", "current"):
            failures = report["live"][key]["rejections"]
            self.assertEqual(len(failures), 5)
            self.assertEqual(failures["second vault underflow"]["code"], 11)
            self.assertEqual(failures["wallet minimum"]["code"], 13)
        self.assertNotIn("rejections", report["historical"]["crust"])
        for group in ("live", "historical"):
            for profile in report[group].values():
                self.assertEqual(len(profile["operations"]), 14)
                for row in profile["operations"].values():
                    self.assertEqual(row["current_wins"] + row["ties"] + row["current_losses"], 2)
        for key, mean in (("c", 250), ("rust", 254.5), ("crust", 57)):
            self.assertEqual(report["historical"][key]["operations"]["Wallet allowance"]["mean"], mean)
        rendered = markdown(report)
        self.assertIn("## Historical", rendered)
        self.assertIn("## Live", rendered)

    def test_incomplete_or_mutated_input(self):
        from scale.matrix.equivalence import equivalent, SAMPLE, typed_source
        fixture = Mock()
        fixture.read_bytes.return_value = SAMPLE
        with self.assertRaisesRegex(ValueError, "oracle input"):
            equivalent(fixture)
        with self.assertRaisesRegex(ValueError, "finance source"):
            typed_source("program replacement")

    def test_cost_pairing_and_tail_regression(self):
        from scale.matrix.equivalence import metrics
        result = metrics([5, 11, 14], [8, 11, 13])
        self.assertEqual((result["current_wins"], result["ties"], result["current_losses"]), (1, 1, 1))
        self.assertEqual(result["max_increase"], 1)
        self.assertEqual(result["p95"], 13)
        with self.assertRaises(ValueError):
            metrics([1, 2], [2])

    def test_oracle_mismatch_and_permutation(self):
        from scale.matrix.equivalence import COMPARE, SAMPLE, images, references, simulate, typed_source
        source = (COMPARE / "full.root").read_text()
        _, peers, _ = references()
        key, _, image = next(images(source, typed_source(source), peers, None))
        first, second = SAMPLE.splitlines()[:2]
        with self.assertRaisesRegex(ValueError, "wrong effects"):
            simulate(key, image, first[:-1] + b"1\n", 2)
        with self.assertRaisesRegex(ValueError, "wrong input pair"):
            simulate(key, image, second, 2)
