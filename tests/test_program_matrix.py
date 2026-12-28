"""Evidence must not promote a performance regression or a changed workload."""
from importlib.util import find_spec
from io import BytesIO
import json
import unittest
from zipfile import ZipFile

from scale.matrix.previous import snapshot


def sample(size=100, costs=(4, 4, 4)):
    return dict(number=1, name="probe", path="probe.root", source="", verification={},
                base_bytes=100, test_bytes=size, cases=[
                    dict(label=str(i), success=i != 2, base_cu=5, test_cu=cost)
                    for i, cost in enumerate(costs)])


@unittest.skipUnless(find_spec("solders"), "matrix requires solders")
class Matrix(unittest.TestCase):
    def test_decision_is_pareto_over_calls(self):
        from scale.matrix.run import summarize
        self.assertEqual(summarize(sample())["decision"], "improved")
        self.assertEqual(summarize(sample(100, (5, 5, 5)))["decision"], "flat")
        self.assertEqual(summarize(sample(101))["decision"], "retain")
        r = summarize(sample(90, (1, 6, 4)))
        self.assertEqual((r["decision"], r["slower"], r["max_increase"]), ("retain", 1, 1))
        self.assertEqual(r["compute"]["test_ok"]["p95"], 6)
        self.assertEqual(summarize(sample(90, (1, 1, 6)))["decision"], "retain")
        controls = sample()
        controls["verification"]["slower_including_controls"] = 1
        self.assertEqual(summarize(controls)["decision"], "retain")
        with self.assertRaises(ValueError):
            summarize(dict(sample(), cases=[]))

    def test_previous_fixture_identity(self):
        from scale.matrix.run import summarize
        prev = summarize(sample())
        new = summarize(sample(90, (2, 3, 6)), prev)
        self.assertEqual(new["since"], dict(test_bytes=-10, test_ok=-3, test_fail=2))
        changed = sample()
        changed["cases"][0]["tx_sha256"] = "altered"
        self.assertNotIn("since", summarize(changed, prev))
        prev["costs"] = [4, 4, 4]
        hidden = summarize(sample(90, (1, 2, 5)), prev)
        self.assertEqual(hidden["decision"], "improved")
        self.assertEqual((hidden["prior_slower"], hidden["prior_max_increase"]), (1, 1))
        self.assertEqual(hidden["prior_regressions"], [{"label": "2", "delta": 1}])
        self.assertNotIn("prior_slower", summarize(changed, prev))

    def test_guard_previous_cases_independent_of_aggregate_improvement(self):
        from scale.matrix.run import check_previous, summarize
        prev = dict(summarize(sample()), costs=[4, 4, 4])
        matched = summarize(sample(99, (1, 4, 4)), prev)
        check_previous([matched])
        for rows in ([], [summarize(sample())], [matched, summarize(sample())]):
            with self.assertRaisesRegex(SystemExit, "Missing previous"):
                check_previous(rows)
        with self.assertRaisesRegex(SystemExit, "Larger ELF"):
            check_previous([summarize(sample(101, (1, 1, 1)), prev)])
        bad = dict(prev, costs=[3, 3, 6])
        with self.assertRaisesRegex(ValueError, "test_ok"):
            summarize(sample(), bad)
        for costs in ((1, 5, 1), (1, 1, 5)):
            r = summarize(sample(90, costs), prev)
            self.assertEqual(r["decision"], "improved")
            with self.assertRaisesRegex(SystemExit, "previous CU"):
                check_previous([r])

    def test_strict_cli_requires_history_and_full_selection(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from unittest.mock import patch
        from scale.matrix.run import main
        for args in ([], ["--previous", "file"], ["--previous-sha", "a"*40],
                     ["--previous", "file", "--previous-sha", "a"*40, "--only", "1-49"]):
            with patch("sys.argv", ["matrix", "--fail-on-slower", *args]), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    main()
                self.assertEqual(exc.exception.code, 2)

    def test_order_and_oracles(self):
        from scale.matrix.run import inputs, selected
        suite = list(inputs(selected("1-50")))
        self.assertEqual([p.number for p in suite], list(range(1, 50)))
        self.assertEqual(len({p.path for p in suite}), 49)
        for p in suite:
            self.assertEqual({c.error is None for c in p.cases}, {True, False}, p.name)
            self.assertTrue(all(c.before == c.after for c in p.cases if c.error is not None))
        for invalid in ("0", "51", "10-9", "1-51"):
            with self.assertRaises(ValueError):
                selected(invalid)


class PriorEvidence(unittest.TestCase):
    def test_previous_costs_are_bound_to_revision_and_inputs(self):
        from scale.matrix.previous import check_costs, with_costs
        row = dict(number=1, fixture="f"*64, test_ok=7, test_fail=2)
        previous = dict(revision="a"*40, rows=[row])
        def fixture(sha):
            data = BytesIO()
            detail = dict(row, cases=[dict(test_cu=x) for x in (7, 2)])
            with ZipFile(data, "w") as z:
                z.writestr("matrix.json", json.dumps(dict(revision=sha, rows=[detail], errors={})))
            return data.getvalue()
        with self.assertRaises(ValueError):
            with_costs(previous, fixture("b"*40))
        with_costs(previous, fixture("a"*40))
        self.assertEqual(row["costs"], [7, 2])
        for invalid in ([1, 1], [True, 8], [-1, 10], []):
            with self.assertRaises(ValueError):
                check_costs(row, invalid)

    def test_pr_baseline_binds_all_rows_and_every_cost(self):
        from scale.matrix.previous import LEAN_BASE, previous, validate
        data = previous("SrMessiSOL/rootbit", LEAN_BASE)
        validate(data, LEAN_BASE, strict=True)
        self.assertEqual(len(data["rows"]), 50)
        self.assertEqual(sum(len(r["costs"]) for r in data["rows"]), 1108)
        with self.assertRaisesRegex(ValueError, "revision"):
            validate(data, "a" * 40, strict=True)
        for index in (0, 49):
            row = data["rows"][index]
            costs = row.pop("costs")
            with self.assertRaisesRegex(ValueError, "missing per-case"):
                validate(data, LEAN_BASE, strict=True)
            row["costs"] = [sum(costs)]
            with self.assertRaisesRegex(ValueError, "278 local"):
                validate(data, LEAN_BASE, strict=True)
            row["costs"] = costs
        data["rows"][0]["test_bytes"] += 8
        with self.assertRaisesRegex(ValueError, "pinned matrix"):
            validate(data, LEAN_BASE, strict=True)
        data["rows"][0]["number"] = True
        with self.assertRaises(ValueError):
            validate(data, LEAN_BASE, strict=True)

    def test_only_a_matching_complete_snapshot(self):
        def archive(count):
            payload = dict(revision="d"*40, rows=[dict(number=n+1, fixture="a"*64,
                           test_bytes=1, test_ok=1, test_fail=2) for n in range(count)])
            stream = BytesIO()
            with ZipFile(stream, "w") as z:
                z.writestr("snapshot.json", json.dumps(payload))
            return stream.getvalue()
        self.assertEqual(len(snapshot(archive(50), "d"*40)["rows"]), 50)
        with self.assertRaises(ValueError):
            snapshot(archive(49), "d"*40)
        with self.assertRaises(ValueError):
            snapshot(archive(50), "a"*40)
