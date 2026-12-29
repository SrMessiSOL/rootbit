"""The cost diagnostic may attribute excess to whole signed histories only."""
import unittest

from scale.matrix import lean_excess, lean_scan


def case(tags, delta, *, failure=None, create=False, label="fixture", match=True):
    group = ("commit" if failure is None else "rollback") if match else "readonly"
    return dict(label=label, tags=tags, group=group, failure=failure, system_create=create,
                scalar_cu=100 + delta, lean_cu=100, tx_sha256="0"*64, strict=match)


class Excess(unittest.TestCase):
    def test_only_positive_excess_on_strict_matches(self):
        rows = [case([5], 9, label="first | tied"), case([5], 9), case([5], -90),
                case([5], 0), case([5], 5, failure=0), case([5], 50, failure=0, match=False),
                case([7], -4)]
        ok, rejected, faster = groups = lean_excess.breakdown(rows)
        self.assertEqual((ok["cases"], ok["higher"], ok["excess"], ok["worst"]), (4, 2, 18, 9))
        self.assertEqual(ok["example"]["index"], 1)
        self.assertEqual((rejected["group"], rejected["excess"]), ("rollback", 5))
        self.assertIsNone(faster["example"])
        self.assertEqual((faster["worst"], faster["excess"]), (0, 0))
        report = lean_scan.markdown(dict(excess_by_history=groups, cases=[],
                                         base_bytes=128, scan_bytes=112))
        self.assertIn("3 of 6 matching histories", report)
        self.assertIn(r"#1 first \| tied | 109 | 100", report)
        self.assertNotIn("| 7 |", report)

    def test_preserve_entire_sequence_and_failure_index(self):
        rows = [case([2], 3), case([2, 2], 2, failure=1),
                case([2, 4], 8, failure=0), case([4, 2], 6, failure=1),
                case([2], 5, create=True, failure=1), case([None], 4, failure=0)]
        groups = lean_excess.breakdown(rows)
        self.assertEqual(len(groups), len(rows))
        self.assertEqual(sum(g["excess"] for g in groups), 28)
        self.assertEqual(sum(g["multiple"] for g in groups), 4)
        self.assertEqual(groups[0]["tags"], [2, 4])
        self.assertEqual(groups[0]["example"]["failure"], 0)
        self.assertEqual(groups[1]["tags"], [4, 2])
        text = "\n".join(lean_excess.markdown(groups))
        self.assertIn("| S, 2 | rollback |", text)
        self.assertIn("| ? | rollback |", text)

    def test_unusable_metadata(self):
        for row in (case([], 2), case([1], 2, failure=1), case([256], 1),
                    dict(case([1], 8), group="rollback"), case([1], 2, create=1)):
            with self.assertRaises(ValueError):
                lean_excess.breakdown([row])
