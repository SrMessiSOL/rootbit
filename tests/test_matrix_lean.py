"""The parallel Lean report cannot turn a partial transcript into a passing port."""

from hashlib import sha256
from pathlib import Path
import unittest
from unittest.mock import patch

from scale.matrix import lean


def transcript():
    """Small synthetic costs with the same counts and headings as the pinned run."""
    labels = [f"case {i}" for i in range(386)]
    lines = [*lean.HEADER, *(f"{name} 1 2" for name in labels)]
    for heading, total, column in (("Signed successful histories", "All accepted", 1),
                                   ("Signed rollbacks with matching errors", "All rejected", 2)):
        lines.extend(["", "## " + heading, "", *lean.TABLE])
        for row in lean.GROUPS:
            n = row[column]
            lines.append(f"| {row[0]} | {n} | {n} | {n} | {2*n} |")
        n = sum(row[column] for row in lean.GROUPS)
        lines.append(f"| {total} | {n} | {n} | {n} | {2*n} |")
    return "\n".join([*lines, "", *lean.FOOTER]), sha256("\n".join(labels).encode()).hexdigest()


class LeanScan(unittest.TestCase):
    def test_scalar_inventory_counts_per_handler(self):
        from scale.matrix.lean_scan import inventory
        first = dict(selectors=[5], sites=[{}], scalar_reads=[], key_sites=None, lookups=[],
                     group_passes=[], assignments=None)
        second = dict(first, selectors=[6], sites=[])
        expected = inventory(dict(handlers=[first, second]))
        self.assertEqual(expected[0], ([5], 1, 0, None, 0, 0))
        first["sites"], second["sites"] = second["sites"], first["sites"]
        self.assertNotEqual(inventory(dict(handlers=[first, second])), expected)

    def test_scalars_preserve_scan_savings_and_lean_control(self):
        from scale.matrix.lean_scan import compare_scalars
        observed = [(("label", "original"), {"gap": "absent"}, (120, 240))]
        rows = [dict(label="label", after=114)]

        def replay(name, images, *, gap):
            self.assertEqual((name, gap), ("label", "absent"))
            return images

        compare_scalars(rows, observed, replay, (114, 240))
        self.assertEqual(rows[0]["scalar_cu"], 114)
        for costs in ((115, 240), (113, 241)):
            with self.assertRaisesRegex(ValueError, "scalar cost"):
                compare_scalars(rows, observed, replay, costs)
        with self.assertRaises(ValueError):
            compare_scalars(rows, [], replay, (114, 240))

    def test_arity_counts_until_failure(self):
        from types import SimpleNamespace
        from scale.matrix.lean_scan import full_records
        calls = [SimpleNamespace(keys=keys) for keys in ([], ["a", "a", "b"], ["a"])]
        for create in (False, True):
            self.assertEqual(full_records(calls, None, create), 3)
            self.assertEqual(full_records(calls, 1 + int(create), create), 2)
            self.assertEqual(full_records(calls, 0, create), 0)

    def test_only_the_dispatcher_can_change(self):
        from scale.matrix.lean_scan import check_handlers
        h = dict(start=16, sites=[{}]*41, scalar_reads=[{}]*93)
        report = dict(handlers=[h])
        tail = b"existing handlers"
        control, candidate = bytes(264) + tail, bytes(248) + tail
        check_handlers(control, candidate, report)
        with self.assertRaisesRegex(ValueError, "shared code"):
            check_handlers(control, candidate[:-1] + b"x", report)
        h["sites"].pop()
        with self.assertRaisesRegex(ValueError, "memory sites"):
            check_handlers(control, candidate, report)


class LeanEvidence(unittest.TestCase):
    def setUp(self):
        self.log, digest = transcript()
        labels = patch.object(lean, "LABELS_SHA", digest)
        labels.start()
        self.addCleanup(labels.stop)

    def test_matching_histories_and_disagreements_stay_separate(self):
        with patch.object(lean, "git", side_effect=["a"*40, ""]):
            report = lean.report(self.log)
        selectors = report["selectors"]
        ids = [selectors[k] for k in ("tested", "partial", "missing")]
        self.assertEqual([len(part) for part in ids], [17, 1, 5])
        self.assertEqual(len(set(sum(ids, []))), selectors["total"])
        self.assertEqual(selectors["partial"], [11])
        self.assertEqual(selectors["missing"], [0, 15, 19, 23, 26])
        matches = sum(report[k][-1]["cases"] for k in ("accepted", "rejected"))
        self.assertEqual(matches, report["strict_matches"])
        self.assertEqual(matches + sum(d["cases"] for d in report["differences"]), report["histories"])
        summary = lean.markdown(report)
        for marker in ("830/869", "17/23", "PrivilegeEscalation", "IllegalOwner", "Three markets",
                       lean.CORE, lean.PORT, lean.ROOTBIT_SHA, lean.LEAN_SHA):
            self.assertIn(marker, summary)
        self.assertNotIn("case 385", summary)

    def test_every_control_and_both_images_are_required(self):
        for line in [*lean.HEADER, *lean.FOOTER, "case 128 1 2",
                     "| Oracle | 23 | 23 | 23 | 46 |", "| All accepted | 386 | 386 | 386 | 772 |"]:
            self.assertIn(line, self.log)
            with self.subTest(line=line), self.assertRaises(ValueError):
                lean.parse(self.log.replace(line, "", 1))

    def test_changed_anchor_or_inconsistent_counts_reject(self):
        for before, after in ((lean.ROOTBIT_SHA, "0"*64), (lean.LEAN_SHA, "0"*64),
                              ("case 1 1 2", "case 0 1 2"), ("case 1 1 2", "case 1 2 2"),
                              ("All rejected | 444", "All rejected | 443"),
                              ("14 read-only", "13 read-only"), ("IllegalOwner", "InvalidAccountData"),
                              ("rolls back 3", "rolls back 2")):
            self.assertIn(before, self.log)
            with self.subTest(before=before), self.assertRaises(ValueError):
                lean.parse(self.log.replace(before, after, 1))
        with self.assertRaises(ValueError):
            lean.parse(self.log + "\nunexpected result")

    def test_other_revision_or_dirty_port_never_runs(self):
        root = Path.cwd().resolve()
        for answers in ([str(root.parent)], [str(root), "0"*40], [str(root), lean.PORT, " M file"]):
            with patch.object(lean, "git", side_effect=answers), \
                    patch.object(lean.subprocess, "check_output") as runner:
                with self.assertRaisesRegex(ValueError, "clean percolator-rootbit"):
                    lean.replay(root)
                runner.assert_not_called()

    def test_clean_pin_runs_the_existing_isolated_checker(self):
        port = Path.cwd().resolve()
        with patch.object(lean, "git", side_effect=[str(port), lean.PORT, ""]), \
                patch.object(lean.subprocess, "check_output", return_value=self.log) as runner:
            self.assertEqual(lean.replay(port), self.log)
        self.assertEqual(runner.call_args.args[0][1:], [
            "-I", "-B", "lean_core/check.py", "--lean-elf", "lean_core/fixtures/core-54c7ebe.elf"])
        self.assertEqual(runner.call_args.kwargs["cwd"], port)
        self.assertEqual(runner.call_args.kwargs["env"]["ROOTBIT_HOME"], str(lean.ROOT))
