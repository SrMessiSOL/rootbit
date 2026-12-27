"""Predicate measurements must isolate one lowering and preserve every receipt."""
from dataclasses import replace
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


def samples():
    return [dict(number=n, name=f"probe {n}", path=f"{n}.root", source="",
                 source_sha256=str(n), verification={}, base_bytes=100, test_bytes=90,
                 cases=[dict(label="accept", success=True, base_cu=8, test_cu=3),
                        dict(label="reject", success=False, base_cu=6, test_cu=6)])
            for n in range(1, 50)]


@unittest.skipUnless(find_spec("solders"), "matrix requires solders")
class Predicates(unittest.TestCase):
    def test_reference_is_the_range_enabled_matrix_build(self):
        from scale.matrix import predicates, run
        from scale.matrix.simple import programs
        for p in list(programs())[3:5]:
            control = run.measure(p)
            row = predicates.measure(p)
            self.assertEqual(row["base_sha256"], control["test_sha256"])
            self.assertLess(row["test_bytes"], row["base_bytes"])
            self.assertEqual([c["base_cu"] for c in row["cases"]],
                             [c["test_cu"] for c in control["cases"]])
            self.assertEqual(run.summarize(row)["fixture"], run.summarize(control)["fixture"])
        wrong = replace(p.cases[0], after=b"wrong state")
        with self.assertRaisesRegex(ValueError, "wrong outcome"):
            predicates.measure(replace(p, cases=(wrong,)))

    def test_incomplete_or_duplicate_inputs_fail(self):
        from scale.matrix.predicates import save
        rows = samples()
        with TemporaryDirectory() as directory:
            out = Path(directory)
            with self.assertRaises(ValueError):
                save(out, rows[:-1])
            rows[-1]["source_sha256"] = rows[0]["source_sha256"]
            with self.assertRaises(ValueError):
                save(out, rows)
            self.assertFalse(list(out.iterdir()))

    def test_regressions_remain_visible_even_with_aggregate_savings(self):
        from scale.matrix.predicates import save
        for change in ("larger", "slower"):
            with self.subTest(change=change), TemporaryDirectory() as directory:
                out = Path(directory)
                rows = samples()
                if change == "larger":
                    rows[0]["test_bytes"] = 101
                else:
                    rows[0]["cases"][1]["test_cu"] = 9
                with self.assertRaises(SystemExit):
                    save(out, rows)
                self.assertEqual(sorted(p.name for p in out.iterdir()),
                                 ["predicates.json", "predicates.md"])
                report = json.loads((out / "predicates.json").read_text(encoding="utf8"))
                self.assertEqual(report["totals"]["success"], 49)
                self.assertEqual(report["totals"]["rejected"], 49)
                self.assertEqual(report["totals"][change], 1)
                self.assertEqual(report["rows"][0]["max_increase"], 3 if change == "slower" else 0)
                self.assertIn("probe 1", (out / "predicates.md").read_text(encoding="utf8"))
