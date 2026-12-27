"""The Lean report cannot turn a partial transcript into a passing port."""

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
    def test_savings_do_not_offset_individual_losses(self):
        from scale.matrix.lean_scan import workload_costs
        rows = [dict(workload="X", group=group, strict=strict, scalar_cu=cost, lean_cu=15)
                for group, strict, cost in (("commit", True, 1), ("commit", True, 18),
                                             ("rollback", True, 19), ("absent", False, 400))]
        self.assertEqual(workload_costs(rows), [
            dict(workload="X", cases=3, successes=2, rootbit_cu=38, lean_cu=45, higher=2, excess=7, worst=4)])

    def test_scalar_inventory_counts_per_handler(self):
        from scale.matrix.lean_scan import inventory
        first = dict(selectors=[5], sites=[{}], scalar_reads=[], key_sites=None, lookups=[],
                     group_passes=[], assignments=None)
        second = dict(first, selectors=[6], sites=[])
        expected = inventory(dict(handlers=[first, second]))
        self.assertEqual(expected[0], ([5], 1, 0, None, 0, 0))
        first["sites"], second["sites"] = second["sites"], first["sites"]
        self.assertNotEqual(inventory(dict(handlers=[first, second])), expected)

    def test_owner_variant_demands_exact_status_on_absent_records_only(self):
        from scale.matrix.lean_scan import compare_ownership
        groups = ("absent", "readonly", "commit", "rollback")
        rows = [dict(label=g, group=g, scalar_cu=10) for g in groups]
        history = [((g, None), dict(gap=g) if g in groups[:2] else {}, (10, 12), g) for g in groups]
        seen = []

        def replay(label, images, **kwargs):
            seen.append(kwargs)
            return (11, 12), label

        self.assertEqual(compare_ownership(rows, history, replay, []),
                         dict(exact=3, readonly=1, higher=4, delta=4))
        self.assertEqual(seen, [{}, {"gap": "readonly"}, {}, {}])
        for observed in (((11, 13), "absent"), ((11, 12), "other")):
            with self.assertRaisesRegex(ValueError, "owner-order"):
                compare_ownership(rows, history, lambda *a, **k: observed, [])

    def test_scalars_preserve_scan_savings_and_lean_control(self):
        from scale.matrix.lean_scan import compare_scalars
        fixture = dict(tx_sha256="signed", initial_sha256="accounts")
        observed = [(("label", "original"), {"gap": "absent"}, (120, 240), fixture)]
        rows = [dict(label="label", after=114)]

        def replay(name, images, *, gap):
            self.assertEqual((name, gap), ("label", "absent"))
            return images, fixture

        compare_scalars(rows, observed, replay, (114, 240))
        self.assertEqual(rows[0]["scalar_cu"], 114)
        for costs in ((115, 240), (113, 241)):
            with self.assertRaisesRegex(ValueError, "scalar cost"):
                compare_scalars(rows, observed, replay, costs)
        with self.assertRaises(ValueError):
            compare_scalars(rows, [], replay, (114, 240))
        for key in fixture:
            changed = {**fixture, key: "different"}
            with self.assertRaisesRegex(ValueError, "changed scalar fixture"):
                compare_scalars(rows, observed, lambda *a, **kw: ((114, 240), changed), (114, 240))

    def test_fixture_includes_account_bytes_ordered_calls_slot_and_permissions(self):
        from types import SimpleNamespace
        from scale.matrix.lean_scan import initial_digest
        a = SimpleNamespace(data=b"", keys=["a", "b"], signed=[], writable=["a"])
        b = SimpleNamespace(data=b"x", keys=["b", "a"], signed=["b"], writable=[])
        state = {"a": b"data", "b": None}

        def digest(calls, initial=state, slot=7):
            return initial_digest(slot, calls, initial, "program", "payer", "portfolio")

        expected = digest([a, b])
        self.assertEqual(expected, digest([a, b], dict(reversed(state.items()))))
        self.assertNotEqual(expected, digest([b, a]))
        self.assertNotEqual(expected, digest([a, b], slot=8))
        for k, v in (("a", b"diff"), ("b", b"")):
            self.assertNotEqual(expected, digest([a, b], {**state, k: v}))
        for key, value in (("signed", ["a"]), ("writable", []), ("keys", ["b", "a"]), ("data", b"x")):
            other = SimpleNamespace(**{**vars(a), key: value})
            self.assertNotEqual(expected, digest([other, b]))

    def test_only_matches_count_in_direct_comparison(self):
        from scale.matrix.lean_scan import strict_comparison
        rows = [dict(group=group, strict=matched, scalar_cu=cu, lean_cu=10)
                for group, matched, cu in (("commit", True, 9), ("commit", True, 10),
                                            ("rollback", True, 17), ("readonly", False, 1),
                                            ("absent", False, 99))]
        result = strict_comparison(rows)
        self.assertEqual(result["commit"], dict(cases=2, rootbit_cu=19, lean_cu=20, rootbit_lower=1,
                                               equal=1, rootbit_higher=0))
        self.assertEqual(result["rollback"], dict(cases=1, rootbit_cu=17, lean_cu=10, rootbit_lower=0,
                                                 equal=0, rootbit_higher=1))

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

    def test_row_50_rejects_changed_histories_and_preserves_strict_costs(self):
        from scale.matrix.run import summarize
        with patch.object(lean, "git", side_effect=["a"*40, ""]):
            control = lean.report(self.log)
        tags = control["selectors"]["tested"] + control["selectors"]["partial"]
        rows = [dict(label=str(i), initial_sha256="c"*64, tx_sha256=f"{i:064x}",
                     group=group, failure=None if group == "commit" else 0,
                     workload="test", tags=[tags[i % len(tags)]], strict=i < 830,
                     before=8, scalar_cu=7, lean_cu=6)
                for i, group in enumerate(["commit"]*386 + ["rollback"]*444
                                          + ["readonly"]*14 + ["absent"]*22)]
        data = dict(control_report=control, revision="a"*40, port=lean.PORT, core=lean.CORE,
                    base_sha256=lean.ROOTBIT_SHA, base_bytes=174648, reference=lean.LEAN_SHA,
                    reference_bytes=265912, base_profile={}, scalar_profile={}, scalar_bytes=150000,
                    scalar_sha256="b"*64, unsupported_trades_unscored=3, cases=rows)
        revision = data["revision"]
        with patch.object(lean, "INPUTS_SHA", lean.inputs_digest(rows)):
            row = summarize(lean.matrix_row(data, revision))
            self.assertEqual((row["number"], row["success"], row["rejected"]), (50, 386, 444))
            self.assertEqual(row["test_fail"], 444*7)
            # A frozen V16 snapshot has no comparable Core workload.
            old = dict(row, path="tests/check_economic.py")
            legacy = summarize(old)
            self.assertNotIn("since", summarize(lean.matrix_row(data, revision), legacy))
            previous = dict(row, costs=[7]*830)
            rows[0].update(lean_cu=17, scalar_cu=8)
            current = summarize(lean.matrix_row(data, revision), previous)
            self.assertEqual(current["prior_slower"], 1)
            with self.assertRaisesRegex(ValueError, "pin"):
                lean.matrix_row(dict(data, port="0"*40), revision)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                lean.matrix_row(dict(data, cases=rows[:-1]), revision)
            with self.assertRaisesRegex(ValueError, "observation"):
                lean.matrix_row(dict(data, cases=rows[:-1]+[dict(rows[-1], strict=True)]), revision)
            for key in ("tx_sha256", "initial_sha256", "tags", "failure"):
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "changed Lean Core inputs"):
                    lean.matrix_row(dict(data, cases=rows[:-1]+[dict(rows[-1], **{key: None})]), revision)

    def test_variable_work_with_fixed_portfolio_size(self):
        from struct import pack, unpack_from
        from scale.matrix.lean_positions import balances
        data = bytes(104) + pack("<4Q", 250, 64, 64, 304) + b"a"*768
        for n in range(1, 9):
            for short in (False, True):
                result = balances(data, n, short)
                self.assertEqual(len(result), 904)
                capital, locked, maintenance, initial = unpack_from("<4Q", result, 104)
                self.assertEqual(capital + locked - 10, initial - int(short))
                self.assertEqual((locked, maintenance, initial), (8*n, 8*n, 38*n))
                self.assertEqual(result[136:], b"a"*(96*n) + bytes((8-n)*96))
        for bad in (0, 9):
            with self.assertRaises(ValueError):
                balances(data, bad, False)
        with self.assertRaises(ValueError):
            balances(bytes(904), 1, False)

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

    def test_both_costs_are_bound_to_each_original_group(self):
        from scale.matrix.lean_scan import bind_groups
        rows = []
        for _, ok, failed in lean.GROUPS:
            rows.extend(dict(group="commit", before=1, lean_cu=2, failure=None) for _ in range(ok))
            rows.extend(dict(group="rollback", before=1, lean_cu=2, failure=1) for _ in range(failed))
        for group, n in (("readonly", 14), ("absent", 22)):
            rows.extend(dict(group=group, before=3, lean_cu=4, failure=0) for _ in range(n))
        control = lean.parse(self.log)
        result = [dict(r) for r in rows]
        bind_groups(result, control)
        self.assertEqual(sum(r["strict"] for r in result), 830)
        self.assertEqual(result[0]["workload"], lean.GROUPS[0][0])
        self.assertIsNone(result[-1]["workload"])
        for key in ("lean_cu", "before"):
            changed = [dict(r) for r in rows]
            changed[0][key] += 1
            with self.assertRaisesRegex(ValueError, "changed control group"):
                bind_groups(changed, control)
        with self.assertRaisesRegex(ValueError, "incomplete signed replay"):
            bind_groups(rows[:-1], control)
        rows[0]["failure"] = 0
        with self.assertRaisesRegex(ValueError, "inconsistent signed outcome"):
            bind_groups(rows, control)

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
