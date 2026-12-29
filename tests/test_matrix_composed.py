"""Conservation, exact failing instruction and byte frames in a five-route program."""
from importlib.util import find_spec
import unittest
from unittest.mock import patch


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "requires LiteSVM and z3-solver")
class Composed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scale.matrix import composed
        cls.report = composed.measure()
        cls.rows = {(r["label"], r["step"]): r for r in cls.report["cases"]}

    def test_distinct_cases_and_frames(self):
        from scale.matrix import composed
        self.assertEqual(len(self.rows), len(self.report["cases"]))
        self.assertEqual(len(self.rows), 60)
        self.assertEqual(sum(r["error"] is None for r in self.rows.values()), 21)
        self.assertIn("12 multi-instruction rollbacks", composed.summary(self.report))
        self.assertEqual({i for r in self.rows.values() for i in r["tags"]}, set(range(5)))
        for build in self.report["builds"].values():
            entry = build["handlers"][1]
            self.assertEqual(entry["tags"], [1, 2])
            write, = entry["assignments"]
            self.assertEqual((write["field"], write["offset"], write["stride"]), ("cash", 0, 24))
        self.assertLess(self.report["builds"]["packed"]["elf_bytes"],
                        self.report["builds"]["control"]["elf_bytes"])
        self.assertLess(self.report["builds"]["ratio"]["elf_bytes"],
                        self.report["builds"]["packed"]["elf_bytes"])
        self.assertTrue(any(r["cu"]["ratio"] < r["cu"]["packed"] for r in self.rows.values()))
        for r in self.rows.values():
            self.assertLessEqual(r["cu"]["packed"], r["cu"]["control"])
            self.assertLessEqual(r["cu"]["ratio"], r["cu"]["packed"])
            if r["error"] is not None:
                self.assertEqual(r["initial_sha256"], r["final_sha256"])

    def test_capacity_and_separate_work_limit(self):
        for i in range(5):
            a, b, c = (self.rows[f"capacity {n}", i] for n in (2, 32, 1000))
            self.assertEqual(len({r["initial_sha256"] for r in (a, b, c)}), 3)
            self.assertEqual(len({r["tx_sha256"] for r in (a, b, c)}), 1)
            self.assertEqual(a["cu"], b["cu"])
            self.assertEqual(a["cu"], c["cu"])
        self.assertEqual(self.report["max_batch"], 20)
        self.assertLessEqual(self.rows["batch 20", 1]["wire_bytes"], 1232)
        self.assertGreater(self.report["first_over_bytes"], 1232)
        self.assertGreater(self.rows["batch 20", 1]["cu"]["packed"],
                           self.rows["batch 4", 1]["cu"]["packed"])

    def test_redeem_mint_buy_vote_finalize(self):
        fail, tx, frozen, end, repeated = (self.rows["capacity 2", i] for i in range(5))
        self.assertEqual((fail["tags"], fail["error"]), ([0, 2, 1], 6508))
        self.assertEqual((tx["tags"], tx["yes"], tx["power"]), ([0, 2, 1, 3], 839, 839))
        self.assertEqual(frozen["final_sha256"], tx["final_sha256"])
        self.assertEqual((end["status"], repeated["error"]), (1, 6411))
        self.assertEqual(self.rows["freeze at first vote", 0]["error"], 6410)
        self.assertEqual(self.rows["freeze at first vote", 1]["error"], 6502)
        self.assertEqual(self.rows["freeze at first vote", 3]["status"], 2)
        self.assertEqual(self.rows["large pool product", 0]["power"], 1149)
        self.assertEqual(self.rows["late version overflow", 0]["error"], 11)
        self.assertEqual(self.rows["finalize rollback", 3]["status"], 0)
        self.assertEqual(self.rows["finalize rollback", 4]["status"], 1)

    def test_last_slot_rollback_and_retry(self):
        first, rollback, retry, second, end = (self.rows["two voters last record", i] for i in range(5))
        self.assertEqual((first["power"], rollback["power"], retry["power"]), (792, 792, 1064))
        self.assertEqual(rollback["error"], 6410)
        self.assertEqual(rollback["final_sha256"], retry["initial_sha256"])
        self.assertEqual((second["yes"], second["deny"], end["status"]), (792, 272, 1))

    def test_untouched_party_and_inventory_are_checked(self):
        from scale.matrix import composed as m
        h = next(m.histories(20))
        initial = m.records(h)
        invalid = {**initial, m.DESK: m.updated(initial[m.DESK], y=(72, 8, h.y-1))}
        with self.assertRaisesRegex(ValueError, "conservation"):
            m.invariants(h, initial, invalid)
        image = m.build()[0]["packed"]
        # Corrupt a private marker in the second holder's untouched book.
        key = m.BOOKS[1]
        altered = {**initial, key: initial[key][:-1] + b"!"}
        with patch.object(m, "expected", return_value=altered):
            with self.assertRaisesRegex(ValueError, "unexpected write"):
                next(m.replay(h, image))
