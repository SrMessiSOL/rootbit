"""Exercise existing matrix oracles in a separate packed layout.

The first and last row must reproduce each original outcome with every
neighbor intact. An out-of-bounds selection must reject with 13, and a
late credit overflow must undo the debit. Each successful call saves
one comparison per store. Rejection cannot become more expensive.
Changing only capacity must preserve the code size and the CU per case.
"""

from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "requires LiteSVM and Z3")
class PackedMatrix(unittest.TestCase):
    def test_signed_supplement(self):
        from scale.matrix.packed import measure, summary

        rows = measure()
        self.assertEqual([(r["number"], r["capacity"]) for r in rows],
                         [(21, 2), (21, 4096), (41, 2), (41, 4096)])
        self.assertEqual(sum(len(r["cases"]) for r in rows), 64)
        self.assertIn("64 signed cases across four builds", summary(rows))
        controls = {}
        for row in rows:
            number = row["number"]
            fields = ["source", "destination"] + (["withheld"] if number == 41 else [])
            self.assertEqual([s["field"] for s in row["stores"]], fields)
            self.assertEqual([s["field"] for s in row["both_stores"]], fields)
            self.assertEqual(row["base_bytes"] - row["scan_bytes"], 16)
            self.assertEqual(row["test_bytes"] - row["both_bytes"], 16)
            self.assertEqual(row["base_bytes"] - row["test_bytes"], 8 * len(fields))
            cases = row["cases"]
            self.assertEqual(sum(c["custom"] is None for c in cases), 4 if number == 21 else 12)
            self.assertEqual([c["custom"] for c in cases[-2:]], [13, 13])
            profile = row["base_bytes"], row["test_bytes"], [
                (c["label"], c["custom"], c["base_cu"], c["test_cu"]) for c in cases]
            self.assertEqual(controls.setdefault(number, profile), profile)
            for case in cases:
                self.assertEqual(case["base_cu"] - case["scan_cu"], 2)
                self.assertEqual(case["test_cu"] - case["both_cu"], 2)
                saved = case["base_cu"] - case["test_cu"]
                expected = {None: len(fields), 11: 1}.get(case["custom"], 0)
                self.assertEqual(saved, expected, case["label"])
                if case["custom"] is not None:
                    self.assertEqual(case["initial_sha256"], case["state_sha256"])
