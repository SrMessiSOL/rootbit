"""Reproduce the reserve and packed account frames, including post-write rollback."""
from importlib.util import find_spec
import unittest
from unittest.mock import patch


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "requires LiteSVM and z3-solver")
class Lending(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scale.matrix import lending
        cls.report = lending.measure()
        cls.rows = {(r["label"], r["step"]): r for r in cls.report["cases"]}

    def test_costs_and_whole_history_coverage(self):
        from scale.matrix import lending
        self.assertEqual(len(self.report["cases"]), 48)
        self.assertEqual(len(self.rows), 48)
        self.assertEqual(sum(row["error"] is None for row in self.rows.values()), 19)
        self.assertIn("4 multi-instruction rollbacks", lending.summary(self.report))
        builds = self.report["builds"]
        for name in ("allocated", "combined"):
            self.assertLess(builds[name]["elf_bytes"], builds["control"]["elf_bytes"])
            self.assertNotEqual(builds[name]["offset_registers"], [2, 2])
        for row in self.rows.values():
            self.assertGreater(row["fee"], 0)
            self.assertLessEqual(row["cu"]["combined"], row["cu"]["control"])
            if row["error"] is not None:
                self.assertEqual(row["initial_sha256"], row["final_sha256"])
        self.assertEqual({r["error"] for r in self.rows.values()},
                         {None, 3, 11, 13, *range(6460, 6473)})

    def test_fractional_debt_and_last_share(self):
        for step, balances in enumerate(((642, 1066), (489, 924))):
            row = self.rows["fractional debt", step]
            self.assertEqual((row["available"], row["supply"]), balances)
        row = self.rows["debt after final share", 0]
        self.assertEqual((row["available"], row["supply"], row["error"]), (1, 1, 6472))
        self.assertEqual(self.rows["illiquid", 0]["error"], 6470)
        self.assertEqual(self.rows["illiquid", 1]["available"], 0)
        self.assertEqual(self.rows["overflow after writes", 0]["error"], 11)

    def test_rollback_is_transaction_local(self):
        prior, fail, retry = (self.rows["restore prior commit", i] for i in range(3))
        self.assertEqual((fail["failed_at"], fail["error"]), (1, 6471))
        self.assertEqual(prior["final_sha256"], fail["final_sha256"])
        self.assertEqual(fail["final_sha256"], retry["initial_sha256"])
        self.assertEqual((prior["available"], fail["available"], retry["available"]), (100, 100, 150))
        self.assertEqual(self.rows["stale third instruction", 0]["failed_at"], 2)

    def test_capacity_vs_work(self):
        self.assertEqual(self.rows["last record", 0]["supply"], 3)
        self.assertEqual(self.rows["last record", 1]["error"], 13)
        self.assertEqual(self.rows["malformed", 0]["error"], 13)
        self.assertEqual(self.report["max_batch"], 22)
        self.assertGreater(self.report["first_over_bytes"], 1232)
        for n in (1, 4, 22):
            fail, commit = (self.rows[f"batch {n}", i] for i in range(2))
            self.assertEqual((fail["failed_at"], fail["error"]), (n-1, 6471))
            self.assertEqual((fail["revision"], commit["revision"]), (0, n))
            self.assertLessEqual(commit["wire_bytes"], 1232)

    def test_inactive_book_bytes_are_observed(self):
        from scale.matrix import lending
        transition = lending.transition

        def altered(*args):
            state = transition(*args)
            state[lending.RIGHT] = state[lending.RIGHT][:-1] + b"!"
            return state

        with patch.object(lending, "transition", altered):
            case = next(lending.histories(22))
            source = lending.Path(lending.__file__).with_suffix(".root").read_text(encoding="utf8")
            image = lending.bundle([(0, source)], **self.report["builds"]["combined"]["options"])
            with self.assertRaisesRegex(ValueError, "unexpected write"):
                next(lending.replay(case, image))
