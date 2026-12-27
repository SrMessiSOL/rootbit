"""Benchmark sample counts must never imply full protocol coverage.

Report only the rows in this run. Local models use their own contracts.
Keep the frozen V16 inventory separate from the Lean replay. Adding
evidence to the report must leave fixture identities and costs intact.
"""
import csv
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scale.matrix import report


def example(number, source="", scope="Checked addition"):
    return dict(number=number, name=f"Example {number}", scope=scope, source=source,
                verification={}, fixture="a"*64, decision="flat", slower=0,
                success=1, rejected=1, cases=[{"test_cu": 5}, {"test_cu": 3}],
                base_bytes=100, test_bytes=100, base_ok=5, test_ok=5, base_fail=3, test_fail=3)


def sample(*rows):
    return dict(revision="a"*40, previous=None, rows=rows, errors={}, catalog=None,
                auxiliary=None, python="3.13", solders="0.29.0")


class MatrixScope(unittest.TestCase):
    @unittest.skipUnless(find_spec("solders"), "matrix requires solders")
    def test_local_workload_inventory(self):
        from scale.matrix.run import inputs
        programs = list(inputs(set(range(1, 50))))
        rows = [report.coverage(vars(p)) for p in programs]
        self.assertEqual(sum(row["case_count"] for row in rows), 278)
        self.assertEqual(sum(row["kind"] == "Local contract" for row in rows), 39)
        self.assertEqual([p.number for p, row in zip(programs, rows)
                          if row["kind"] == "Protocol model"], [21, 22, *range(41, 49)])
        self.assertTrue(all(row["limits"] for row in rows))

    def test_partial_reports_preserve_previous_costs_and_separate_references(self):
        model = example(21, "https://example.org/source", "Local mint and precision model")
        port = example(50, "https://example.org/port", "V16 economic cycle")
        with TemporaryDirectory() as directory:
            out = Path(directory)
            report.save(out, sample(model, port))
            for path in ("summary.md", "Rootbit-50-Report.html"):
                text = (out / path).read_text(encoding="utf8")
                for phrase in ("2 / 50 workloads", model["scope"], "Protocol model",
                               "Frozen Rust V16", "19 missing tags", "Lean Core"):
                    self.assertIn(phrase, text)
            a, b = json.loads((out / "matrix.json").read_text())["rows"]
            self.assertEqual(a["case_count"], 2)
            self.assertEqual(b["dispatch_tags"], dict(covered=31, total=50, missing=19))
            self.assertNotIn("dispatch_tags", a)
            with (out / "matrix.csv").open(encoding="utf8", newline="") as handle:
                self.assertEqual([r["kind"] for r in csv.DictReader(handle)],
                                 ["Protocol model", "Frozen Rust V16"])
            snapshot = json.loads((out / "snapshot.json").read_text())
            self.assertEqual(snapshot["rows"], [
                dict(number=n, fixture="a"*64, test_bytes=100, test_ok=5, test_fail=3, costs=[5, 3])
                for n in (21, 50)])
            self.assertNotIn("kind", model)

    def test_failed_rows_are_not_counted(self):
        data = sample(example(1))
        data["errors"] = {"50": "no reference"}
        text = report.html(data)
        self.assertIn("INCOMPLETE", text)
        self.assertIn("1 / 50 workloads", text)
        self.assertIn("Local contract", text)
        self.assertNotIn("19 missing tags", text)
        self.assertNotIn("Frozen Rust V16", text)
