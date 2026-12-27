"""A theater cue sheet and an independent printer palette."""

from importlib.util import find_spec
import unittest
from unittest.mock import patch

from rb import numeric, record_views
from tools.check_records import check_records, prove_range


CUES = """program cues
checked integers
record Sound tempo:u64 detune:i128
record Cue ...Sound ticks:u128 light:u8
input slot:u64 value:i128 length:u128 on:u8
account sheet mut owned prefix rev:u8
zero_tail(sheet)
view mut cue = tail(sheet)[slot] as Cue
    cue.tempo = 60
    cue.detune = value
    cue.ticks = length
    cue.light = on
    cue.light = 0
endview
accept
"""

PALETTE = """program palette
checked integers
record Ink red:u8 green:u16 blue:u32 alpha:u8
input count:u64 r:u8 g:u16 b:u32 a:u8
account page mut owned grow revision:u16
store64(tail(page), 0, 9)
for slot in 0..count limit 32
    view mut ink = tail(page)[slot] as Ink
        ink.red = r
        ink.green = g
        ink.blue = b
        ink.alpha = a
    endview
done
accept
"""


@unittest.skipUnless(find_spec("z3"), "install z3-solver for record checks")
class RecordFrames(unittest.TestCase):
    def test_wide_intermediate_and_overwritten_field(self):
        expected = [("tempo", 0, 1), ("detune", 8, 2), ("ticks", 24, 2),
                    ("light", 40, 1), ("light", 40, 1)]
        for optimize in (False, True):
            report = check_records(CUES, optimize)
            rows = report["assignments"]
            self.assertEqual([(a["field"], a["offset"], len(a["pcs"])) for a in rows], expected)
            self.assertEqual({a["stride"] for a in rows}, {41})
            self.assertEqual([r["kind"] for r in report["word_only"]], ["clear"])
            self.assertEqual(len({pc for a in rows for pc in a["pcs"]}), 7)

    def test_all_mask_widths_on_a_single_word(self):
        for optimize in (False, True):
            report = check_records(PALETTE, optimize)
            self.assertEqual([x["offset"] for x in report["assignments"]], [0, 1, 3, 7])
            self.assertEqual([r["kind"] for r in report["word_only"]], ["word"])

    def test_no_member_claim_for_untyped_bytes(self):
        raw = PALETTE[:PALETTE.index("for slot")] + "accept\n"
        with self.assertRaisesRegex(ValueError, "no dynamic record"):
            check_records(raw)

    def change(self, text, before, after, message):
        expanded = record_views.expand(text)
        self.assertIn(before, expanded)
        modified = expanded.replace(before, after, 1)
        with patch.object(record_views, "expand", return_value=modified):
            with self.assertRaisesRegex(ValueError, message):
                check_records(text)

    def test_wrong_offset_even_inside_same_record(self):
        self.change(CUES, "rbpackedtmp8 + 8,", "rbpackedtmp8 + 9,", "displacement")

    def test_lost_low_bytes_in_narrow_store(self):
        self.change(PALETTE, "rbpackedtmp12word % 72057594037927936",
                    "rbpackedtmp12word % 256", "unproved record")

    def test_high_half_wrong_even_if_in_range(self):
        self.change(CUES, "rbpackedtmp10bits /", "rbpackedtmp10bits %", "unproved record")

    def test_partial_record_and_index_guards(self):
        self.change(CUES, "% 41 == 0", "% 41 == 1", "unexpected expansion")
        self.change(CUES, "index < rbpackedtmp8bytes", "index <= rbpackedtmp8bytes",
                    "unexpected expansion")

    def test_physical_limb_mismatch(self):
        lower = numeric.lower

        def altered(*args, **kwargs):
            text, layouts = lower(*args, **kwargs)
            self.assertIn("__rb17quot(", text)
            return text.replace("__rb17quot(", "__rb17remlo(", 1), layouts

        with patch.object(numeric, "lower", altered):
            with self.assertRaisesRegex(ValueError, "unexpected expansion"):
                check_records(CUES)

    def test_unknown_and_vacuous_queries_fail(self):
        import z3
        prove_range.cache_clear()
        for outcome in (z3.unknown, z3.unsat):
            with patch.object(z3.Solver, "check", return_value=outcome):
                with self.assertRaisesRegex(ValueError, "record domain"):
                    check_records(CUES)


if __name__ == "__main__":
    unittest.main()
