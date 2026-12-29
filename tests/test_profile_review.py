"""Costs, not a prewritten decision, control the promotion check."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scale.matrix import profile_review as review


class ProfileReview(unittest.TestCase):
    def test_reject_a_single_regression_even_with_a_large_net_saving(self):
        costs = review.delta([99, 2], [10, 3])
        self.assertLess(costs["delta"], 0)
        self.assertEqual(review.decision({"sample": costs})["blocked"], ["sample"])
        win = review.delta([3, 2], [1, 2])
        self.assertEqual(review.decision({"sample": win})["decision"], "eligible for independent review")
        self.assertEqual(review.decision({"larger": dict(win, before=72, after=80)})["decision"], "hold")

    def test_match_outcomes_and_inputs_before_measuring(self):
        trial = dict(tx_sha256="a"*64, initial_sha256="b"*64, lean_cu=3,
                     rootbit_cu=2, failure=1, error="InvalidArgument")
        self.assertEqual(review.compare_probes([trial], [dict(trial, rootbit_cu=1)], 1)["lower"], 1)
        for change in (dict(initial_sha256="c"*64), dict(tx_sha256="d"*64),
                       dict(failure=0), dict(error=None), dict(lean_cu=4), dict(rootbit_cu=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                review.compare_probes([trial], [dict(trial, **change)], 1)
        with self.assertRaises(ValueError):
            review.compare_probes([trial]*2, [trial]*2, 2)

    def test_permission_costs_bound_to_entry_image(self):
        rows = [dict(label=str(i), group="readonly", lean_cu=5,
                     initial_sha256="b"*64, tx_sha256=f"{i:064x}") for i in range(14)]
        entry = dict(exact=852, readonly=14, sha256="e"*64, original_cu=[2]*14)
        probes = [dict(case=r["label"], initial_sha256=r["initial_sha256"], tx_sha256=r["tx_sha256"],
                       lean_cu=5, rootbit_cu=3, base_cu=2) for r in rows]
        extras = [dict(probes[0], tx_sha256=f"{i:064x}") for i in range(14, 105)]
        target = dict(exact=866, prior_sha256=entry["sha256"], original_cu=[3]*14,
                      readonly=probes, additional=extras)
        self.assertEqual(len(review.check_permissions(rows, entry, target)), 14)
        for count in (0, 13, 15, None):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, "permission control"):
                changed = dict(entry, readonly=count)
                if count is None:
                    del changed["readonly"]
                review.check_permissions(rows, changed, target)
        for change in (dict(prior_sha256="f"*64), dict(exact=865), dict(additional=extras[:-1]),
                       dict(readonly=probes[::-1]), dict(original_cu=[4]*14)):
            with self.assertRaises(ValueError):
                review.check_permissions(rows, entry, dict(target, **change))

    def test_four_way_review_isolates_dispatch_from_permission_costs(self):
        # Isolate the profile comparisons from the separate frozen input digest test.
        def samples(count, start=0):
            return [dict(initial_sha256="a"*64, tx_sha256=f"{i:064x}", lean_cu=10, rootbit_cu=5)
                    for i in range(start, start+count)]

        rows = [dict(r, label=str(i), group="readonly" if i < 14 else "commit")
                for i, r in enumerate(samples(866))]
        probes = dict(arity=samples(41), lifecycle=samples(48, 41), additional=samples(25, 89))
        for i, r in enumerate(probes["arity"]):
            r.update(prior=False, requested=i+1, rootbit_invalid_argument_at=0, lean_invalid_argument_at=0)

        def pair(a, b, size):
            entry = dict(exact=852, readonly=14, sha256=a*64, size=size, original_cu=[5]*866)
            costs = [6]*14 + [4]*852
            terminal = dict(exact=866, sha256=b*64, prior_sha256=entry["sha256"], size=size-1,
                            original_cu=costs, change=review.delta(entry["original_cu"], costs),
                            readonly=[dict(r, case=str(i), base_cu=5, rootbit_cu=6)
                                      for i, r in enumerate(samples(14))], additional=samples(91, 14))
            return entry, terminal

        exact, fixed = pair("a", "b", 100)
        shared, final = pair("c", "d", 90)
        exact.update(probes, shared=shared)
        fixed.update(arity=probes["arity"], lifecycle=probes["lifecycle"], trades=probes["additional"])
        shared.update(probes, permissions=final, fixed_permissions=fixed, extended=samples(36),
                      change=review.delta(exact["original_cu"], shared["original_cu"]),
                      changes={key: review.compare_probes(v, v, len(v)) for key, v in probes.items()})
        data = dict(cases=rows, linked_profiles=[dict(grouped=exact)])
        with patch.object(review.lean, "matrix_row") as validate:
            result = review.assess(data, "f"*40)
            validate.assert_called_once_with(data, "f"*40)
            self.assertEqual(result["blocked"], ["permissions", "fixed_permissions", "combined"])
            self.assertEqual(result["steps"]["same_permissions"]["higher"], 0)
            self.assertEqual(result["steps"]["combined"]["higher"], 14)
            self.assertEqual(len(result["images"]), 4)
            fixed["prior_sha256"] = shared["sha256"]
            with self.assertRaisesRegex(ValueError, "permission control"):
                review.assess(data, "f"*40)
            fixed["prior_sha256"] = exact["sha256"]
            del shared["readonly"]
            with self.assertRaisesRegex(ValueError, "permission control"):
                review.assess(data, "f"*40)

    def test_recompute_and_fail_closed_only_for_requested_qualification(self):
        head = "f"*40
        with TemporaryDirectory() as tmp, patch.object(review.subprocess, "check_output", return_value=head), \
                patch.object(review.lean, "dirty", return_value=False) as dirty, patch.object(review, "assess") as assess:
            path = Path(tmp)
            (path/"lean-scan.json").write_text("{}", encoding="utf8")
            summary = path/"profile-review.json"
            summary.write_text('{"decision":"eligible for independent review"}', encoding="utf8")
            result = dict(images={}, steps={}, decision="hold", blocked=["shared"])
            assess.return_value = result
            args = ["--out", tmp, "--expect", head]
            review.main(args)
            self.assertEqual(json.loads(summary.read_bytes())["decision"], "hold")
            with self.assertRaisesRegex(SystemExit, "Profile held"):
                review.main([*args, "--require-eligible"])
            assess.assert_called_with({}, head)
            with self.assertRaisesRegex(ValueError, "unexpected checkout"):
                review.main(["--out", tmp, "--expect", "e"*40])
            with self.assertRaisesRegex(ValueError, "clean pinned"):
                review.main(["--out", tmp, "--require-eligible"])
            dirty.return_value = True
            review.main(args)
            assess.assert_called_with({}, head+"+local")
            with self.assertRaisesRegex(ValueError, "clean pinned"):
                review.main([*args, "--require-eligible"])
            dirty.return_value = False
            assess.return_value = dict(result, **review.decision({"smaller": review.delta([2], [1])}))
            review.main([*args, "--require-eligible"])
