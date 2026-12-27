"""Benchmark sample counts must never imply full protocol coverage.

Report only the rows in this run. Local models use their own contracts.
Use only matching Lean histories in the primary score. Adding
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


def lean_example():
    row = example(50, "https://example.org/port", "Core subset")
    row.update(lean_bytes=300, lean_sha256="c"*64, strict_matches=2, histories=4,
               selectors=dict(tested=[1, 2], partial=[3], missing=[4], total=4),
               differences=[dict(cases=1, condition="Different error"),
                            dict(cases=1, condition="Unsupported trade")])
    row["cases"] = [dict(success=True, base_cu=5, test_cu=5, lean_cu=8),
                    dict(success=False, base_cu=3, test_cu=3, lean_cu=2)]
    return row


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
        port = lean_example()
        with TemporaryDirectory() as directory:
            out = Path(directory)
            report.save(out, sample(model, port))
            for path in ("summary.md", "Rootbit-50-Report.html"):
                text = (out / path).read_text(encoding="utf8")
                for phrase in ("2 / 50 workloads", model["scope"], "Protocol model",
                               "Percolator Lean Core", "2/4 strict matches", "2/4 selectors",
                               "1 partial", "1 missing", "lean-scan.md", "Different error", "Unsupported trade"):
                    self.assertIn(phrase, text)
                self.assertNotIn("31 tags", text)
            a, b = json.loads((out / "matrix.json").read_text())["rows"]
            self.assertEqual(a["case_count"], 2)
            self.assertEqual(b["selectors"], port["selectors"])
            self.assertEqual((b["case_count"], b["histories"]), (2, 4))
            self.assertNotIn("selectors", a)
            with (out / "matrix.csv").open(encoding="utf8", newline="") as handle:
                local, core = csv.DictReader(handle)
                self.assertEqual(local["kind"], "Protocol model")
                self.assertEqual(local["lean_bytes"], "")
                self.assertEqual(core["kind"], "Percolator Lean Core")
                self.assertEqual([core[k] for k in ("lean_bytes", "lean_ok", "lean_fail")],
                                 ["300", "8", "2"])
            snapshot = json.loads((out / "snapshot.json").read_text())
            self.assertEqual(snapshot["rows"], [
                dict(number=n, fixture="a"*64, test_bytes=100, test_ok=5, test_fail=3, costs=[5, 3])
                for n in (21, 50)])
            self.assertNotIn("kind", model)

    def test_lean_costs_have_their_own_reference(self):
        port = lean_example()
        text = report.html(sample(port))
        self.assertNotIn("Rows 1–49", text)
        self.assertIn('href="lean-scan.md"', text)
        self.assertIn('scope="col"', text)
        title, _, values = next(s for s in report.sections(sample(port)) if "strict matches" in s[0])
        self.assertIn("Lean Core", title)
        self.assertEqual(values[-1][1:4], ["300", "8", "2"])
        self.assertEqual(values[1][4:], [1, 0, 1])
        self.assertNotIn("lean_ok", port)

    def test_failed_rows_are_not_counted(self):
        data = sample(example(1))
        data["errors"] = {"50": "no reference"}
        text = report.html(data)
        self.assertIn("INCOMPLETE", text)
        self.assertIn("1 / 50 workloads", text)
        self.assertIn("Local contract", text)
        self.assertNotIn("Lean Core", text)
        self.assertNotIn("lean-scan.md", text)

    def test_unmatched_history_cannot_be_counted(self):
        port = lean_example()
        port["cases"].append(dict(success=False, lean_cu=40, test_cu=10))
        with self.assertRaisesRegex(ValueError, "strict Lean matches"):
            report.coverage(port)
