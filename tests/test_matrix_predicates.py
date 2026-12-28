"""Predicate measurements must isolate one lowering and preserve every receipt."""
from dataclasses import replace
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


def samples():
    return [dict(number=n, name=f"probe {n}", path=f"{n}.root", source="",
                 source_sha256=str(n), verification={}, base_bytes=100, test_bytes=90,
                 cases=[dict(label="accept", success=True, base_cu=8, test_cu=3),
                        dict(label="reject", success=False, base_cu=6, test_cu=6)])
            for n in range(1, 50)]


@unittest.skipUnless(find_spec("solders"), "matrix requires solders")
class Predicates(unittest.TestCase):
    def test_field_range_control_keeps_private_spills_and_the_same_ir(self):
        from scale.matrix import predicates
        from scale.matrix.simple import programs
        p = list(programs())[7]
        control = predicates.measure_spills(p)
        with patch.object(predicates, "compile_program", wraps=predicates.compile_program) as compile_pair:
            pair = predicates.measure_field_ranges(p)
        before, after = compile_pair.call_args_list
        self.assertEqual(before.args, after.args)
        self.assertEqual(before.kwargs, dict(predicates.OPTIONS, reuse_literals=True,
                                            private_spills=True, field_ranges=False))
        self.assertEqual(after.kwargs, dict(before.kwargs, field_ranges=True))
        self.assertEqual(pair["verification"], control["verification"])
        self.assertEqual(pair["base_sha256"], control["test_sha256"])
        self.assertEqual([(c["tx_sha256"], c["base_cu"]) for c in pair["cases"]],
                         [(c["tx_sha256"], c["test_cu"]) for c in control["cases"]])

    def test_field_range_report_exposes_each_regression_and_rejects_changed_ir(self):
        from scale.matrix import predicates
        with TemporaryDirectory() as directory:
            out = Path(directory)
            rows = samples()
            for row in rows:
                row["verification"] = dict(base_ir_sha256="a"*64, test_ir_sha256="a"*64)
            with self.assertRaisesRegex(ValueError, "only one"):
                predicates.save(out, rows, spills=True, field_ranges=True)
            rows[-1]["verification"]["test_ir_sha256"] = "b"*64
            with self.assertRaisesRegex(ValueError, "identical IR"):
                predicates.save(out, rows, field_ranges=True)
            rows[-1]["verification"]["test_ir_sha256"] = "a"*64
            for issue in ("larger", "slower_ok", "slower_fail"):
                with self.subTest(issue=issue):
                    row = rows[0]
                    row["test_bytes"] = 101 if issue == "larger" else 90
                    row["cases"][0]["test_cu"] = 9 if issue == "slower_ok" else 3
                    row["cases"][1]["test_cu"] = 7 if issue == "slower_fail" else 6
                    with self.assertRaisesRegex(SystemExit, "field-ranges.json"):
                        predicates.save(out, rows, field_ranges=True)
                    report = json.loads((out / "field-ranges.json").read_text(encoding="utf8"))
                    self.assertEqual(report["options"], dict(predicates.SPILL_CONTROL, private_spills=True))
                    self.assertEqual(report["field_ranges"], [False, True])
                    self.assertEqual(report["totals"][issue], 1)
                    self.assertIn("`field_ranges`", (out / "field-ranges.md").read_text(encoding="utf8"))
                    self.assertEqual(sorted(p.name for p in out.iterdir()), ["field-ranges.json", "field-ranges.md"])

    def test_private_spills_compare_to_the_full_scalar_control(self):
        from scale.matrix import predicates
        from scale.matrix.simple import programs
        p = list(programs())[7]
        control = predicates.measure_profiles(p)["+".join(predicates.FLAGS)]
        pair = predicates.measure_spills(p)
        self.assertEqual(pair["base_sha256"], control["test_sha256"])
        self.assertEqual(pair["verification"]["base_ir_sha256"], pair["verification"]["test_ir_sha256"])
        self.assertEqual([(c["tx_sha256"], c["base_cu"]) for c in pair["cases"]],
                         [(c["tx_sha256"], c["test_cu"]) for c in control["cases"]])
        self.assertLess(pair["test_bytes"], pair["base_bytes"])
        with TemporaryDirectory() as directory:
            out = Path(directory)
            rows = samples()
            rows[0]["cases"][1]["test_cu"] += 1
            with self.assertRaisesRegex(SystemExit, "private-spills.json"):
                predicates.save(out, rows, spills=True)
            report = json.loads((out / "private-spills.json").read_text(encoding="utf8"))
            self.assertEqual(report["private_spills"], [False, True])
            self.assertEqual(report["totals"]["slower_fail"], 1)
            self.assertIn("`private_spills`", (out / "private-spills.md").read_text(encoding="utf8"))
            self.assertFalse((out / "predicates.json").exists())

    def test_all_scalar_combinations_share_only_identical_program_images(self):
        from scale.matrix import predicates
        from scale.matrix.simple import programs
        p = list(programs())[3]
        with patch.object(predicates, "measure_pair", wraps=predicates.measure_pair) as paired:
            rows = predicates.measure_profiles(p)
            self.assertEqual(len(rows), 8)
            distinct = {row["test_sha256"] for row in rows.values()}
            self.assertEqual(paired.call_count, max(1, len(distinct) - 1))
            self.assertLess(len(distinct), len(rows))
            # The same source and ELF with a different oracle must execute again.
            bad = replace(p.cases[0], after=b"bad outcome")
            with self.assertRaisesRegex(ValueError, "wrong outcome"):
                predicates.measure_profiles(replace(p, cases=(bad,)))
        self.assertEqual(rows["compact_predicates"], predicates.measure(p))
        self.assertEqual(rows["control"]["base_sha256"], rows["control"]["test_sha256"])
        self.assertTrue(all(c["test_cu"] == c["base_cu"] for c in rows["control"]["cases"]))
        self.assertEqual(len({tuple(flags.values()) for flags in predicates.PROFILES.values()}), 8)

    def test_scalar_report_shows_regressions_and_keeps_predicate_gate(self):
        from scale.matrix import predicates
        from copy import deepcopy
        rows = [{key: deepcopy(r) for key in predicates.PROFILES} for r in samples()]
        for r in rows:
            for variant in r.values():
                variant["base_sha256"] = "a"*64
        slow = rows[0]["signed_word"]
        slow["test_bytes"] = 108
        slow["cases"][1]["test_cu"] += 4
        with TemporaryDirectory() as directory:
            out = Path(directory)
            predicates.save_profiles(out, rows)
            data = json.loads((out / "scalars.json").read_text(encoding="utf8"))
            self.assertEqual(set(data["profiles"]), set(predicates.PROFILES))
            self.assertEqual(data["profiles"]["signed_word"]["totals"]["larger"], 1)
            self.assertEqual(data["profiles"]["signed_word"]["totals"]["slower_fail"], 1)
            self.assertIn("signed_word", (out / "scalars.md").read_text(encoding="utf8"))
            self.assertEqual(data["profiles"]["signed_word"]["rows"][0]["cases"][1]["test_cu"], 10)
            self.assertTrue((out / "predicates.md").is_file())
            combined = rows[0]["+".join(predicates.FLAGS)]
            combined["test_bytes"] = 101
            with self.assertRaisesRegex(SystemExit, "Combined"):
                predicates.save_profiles(out, rows)
            combined["test_bytes"] = 90
            combined["cases"][1]["test_cu"] += 1
            with self.assertRaisesRegex(SystemExit, "Combined"):
                predicates.save_profiles(out, rows)
            combined["cases"][1]["test_cu"] -= 1
            rows[0]["compact_predicates"]["cases"][1]["test_cu"] += 5
            with self.assertRaises(SystemExit):
                predicates.save_profiles(out, rows)
            rows[1]["reuse_literals"]["cases"][0]["base_cu"] += 1
            with self.assertRaisesRegex(ValueError, "control"):
                predicates.save_profiles(out, rows)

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
