"""A model, a rebuilt ELF and its linked store inventory are separate claims."""
from importlib.util import find_spec
import json
from pathlib import Path
from struct import unpack_from
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "VM and solver required")
class FoundationEvidence(unittest.TestCase):
    def test_coverage_counts_originals_once_and_checks_both_path_and_hash(self):
        from scale.foundation import coverage
        peers = [dict(path=str(i), elf_bytes=100, elf_sha256="original", framework="anchor")
                 for i in range(coverage.COUNTS["anchor"])]
        probes = dict(commit=coverage.COMMIT, rows=peers)
        row = dict(path="0", cases=[dict(comparison="adapted success")],
                   upstream_sha256="original", upstream_bytes=100)
        report = dict(commit=coverage.COMMIT, group="anchor", rows=[row])
        args = "anchor", probes, {"token22": report}
        result = coverage.inventory(*args)
        self.assertEqual(result["0"], "adapted workflow")
        self.assertEqual(result["1"], "reference only")
        report["rows"].append(row)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            coverage.inventory(*args)
        report["rows"].pop()
        row["upstream_sha256"] = "different"
        with self.assertRaisesRegex(ValueError, "image mismatch"):
            coverage.inventory(*args)

    def test_promotion_needs_distinct_topics_and_no_hidden_cost_increases(self):
        from scale.foundation.profiles import review
        def row(path):
            return dict(path=path, before_bytes=640, after_bytes=632, costs=[])
        rows = [row("basics/counter/native/program"), row("basics/counter/pinocchio/program")]
        results = dict(rows=rows, higher=0, larger=0, slower_probes=[])
        self.assertFalse(review(results, True)["ready_for_review"])
        rows.append(row("basics/account/native/program"))
        self.assertTrue(review(results, True)["ready_for_review"])
        self.assertFalse(review(results, False)["ready_for_review"])
        for change in (dict(larger=1), dict(higher=1), dict(slower_probes=[{"delta": 1}])):
            self.assertFalse(review({**results, **change}, True)["ready_for_review"])

    def test_cross_process_baseline_includes_both_builds_and_each_cost(self):
        from copy import deepcopy
        from scale.foundation import paired, profiles
        case = dict(tx_sha256="signed", error=None, rootbit_cu=8, upstream_cu=10)
        rows = [dict(status="paired", cases=[case], rootbit_sha256="first", upstream_sha256="second")]
        observed = rows, [], []
        recorded = dict(commit=profiles.COMMIT, rows=rows, totals=paired.totals(rows),
                        differences=[], policy_cases=[], system_sweep=None)
        profiles.verify_baseline(observed, recorded)
        for key in ("upstream_sha256", "rootbit_sha256", "rootbit_cu", "upstream_cu", "tx_sha256"):
            with self.subTest(key=key):
                changed = deepcopy(recorded)
                row = changed["rows"][0]
                target = row if key in row else row["cases"][0]
                target[key] = 99
                with self.assertRaisesRegex(ValueError, "unreproduced"):
                    profiles.verify_baseline(observed, changed)

    def test_profile_comparison_preserves_observable_receipts_and_write_shapes(self):
        from copy import deepcopy
        from scale.foundation.profiles import compare
        case = dict(name="write", tx_sha256="a", error=None, rootbit_cu=8, upstream_cu=10)
        row = dict(status="paired", path="bank", cases=[case], fields=[dict(pcs=[3], offset=7)],
                   rootbit_sha256="old", rootbit_bytes=640)
        before = [row], [dict(rootbit_error=4)], [dict(upstream_error="InvalidSeeds")]
        after = deepcopy(before)
        after[0][0]["cases"][0]["rootbit_cu"] += 1
        after[0][0]["fields"][0]["pcs"] = [4]
        self.assertEqual(compare(before, after)["higher"], 1)
        for index, key in ((1, "rootbit_error"), (2, "upstream_error")):
            bad = deepcopy(after)
            bad[index][0][key] = None
            with self.assertRaisesRegex(ValueError, "excluded"):
                compare(before, bad)
        for part, key in (("cases", "tx_sha256"), ("cases", "error"), ("fields", "offset")):
            bad = deepcopy(after)
            bad[0][0][part][0][key] = "different"
            with self.assertRaisesRegex(ValueError, "profile changed"):
                compare(before, bad)

    def test_failed_trial_restores_baseline(self):
        from unittest.mock import patch
        from scale.foundation import profiles
        saved = profiles.paired.OPTIONS.copy()
        with patch.object(profiles.paired, "full_suite", side_effect=ValueError("stop")):
            with self.assertRaisesRegex(ValueError, "stop"):
                profiles.observe(None, None, ("compact_scan",))
        self.assertEqual(profiles.paired.OPTIONS, saved)

    def test_candidate_digest_includes_profile_and_excluded_costs(self):
        from scale.foundation import profiles
        obs = ([], [dict(rootbit_cu=100)], [dict(rootbit_cu=123)])
        digest = profiles.trial_digest(("packed_loads",), obs)
        self.assertNotEqual(digest, profiles.trial_digest(("compact_scan",), obs))
        for group in obs[1:]:
            group[0]["rootbit_cu"] += 1
            self.assertNotEqual(digest, profiles.trial_digest(("packed_loads",), obs))
            group[0]["rootbit_cu"] -= 1

    def test_incomplete_or_changed_candidate_replay_cannot_qualify(self):
        from unittest.mock import patch
        from scale.foundation import profiles
        case = dict(name="write", tx_sha256="signed", error=None, rootbit_cu=8, upstream_cu=10)
        rows = [dict(status="paired", path="basics/a/native/program", cases=[case],
                     rootbit_sha256="first", upstream_sha256="second", rootbit_bytes=600)]
        record = dict(commit=profiles.COMMIT, rows=rows, totals=profiles.paired.totals(rows),
                      differences=[], policy_cases=[])
        with TemporaryDirectory() as tmp, patch.object(profiles, "observe", return_value=(rows, [], [])), \
                patch.object(profiles.subprocess, "check_output", return_value="{}") as worker:
            out = Path(tmp)
            ref = out / "pairs.json"
            ref.write_text(json.dumps(record))
            with self.assertRaisesRegex(ValueError, "incomplete candidate replay"):
                profiles.run(out, ref, out, ref)
            worker.return_value = json.dumps({" + ".join(flags): "0"*64 for flags in profiles.TRIALS})
            with self.assertRaisesRegex(ValueError, "unreproduced candidate"):
                profiles.run(out, ref, out, ref)
            self.assertFalse((out / "foundation-profiles.json").exists())

    def test_linked_store_offset_and_expected_width_are_binding(self):
        from scale.foundation import paired as p
        fields = []
        image = bytearray(p.compile_example("counter", "native", fields))
        routes = [(0, (p.HERE / "counter.root").read_text(encoding="utf8"))]
        options = dict(p.OPTIONS, errors={"accounts": "NotEnoughAccountKeys"})
        with self.assertRaisesRegex(ValueError, "write inventory"):
            p.certify_fields(bytes(image), routes, options, [([0], "state", "count", 0, 4)])
        segment = unpack_from("<Q", image, 32)[0]
        start = unpack_from("<Q", image, segment + 8)[0]
        pc, = fields[0]["pcs"]
        image[start + 8*pc + 2] ^= 1
        with self.assertRaisesRegex(ValueError, "unexpected fixed store"):
            p.certify_fields(bytes(image), routes, options, [([0], "state", "count", 0, 8)])

    def test_model_only_does_not_inflate_results(self):
        from scale.foundation import paired as p
        from scale.foundation.catalog import COMMIT
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            rows = p.full_suite()
            self.assertEqual((len(rows), sum(len(r["cases"]) for r in rows)), (17, 140))
            self.assertEqual(sum(len(r.get("fields", [])) for r in rows), 7)
            p.save(rows, out)
            report = json.loads((out / "foundation-pairs.json").read_text(encoding="utf8"))
            self.assertEqual(set(report["totals"].values()), {0})
            self.assertIsNone(report["differences"])
            fake = out / "foundation.json"
            fake.write_text(json.dumps(dict(commit=COMMIT, rows=[])), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "unmatched upstream image"):
                p.full_suite(inventory=fake)
