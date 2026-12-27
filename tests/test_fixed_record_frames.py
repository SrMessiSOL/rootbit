"""Check the boundary between fixed word and record certificates."""

from hashlib import sha256
from importlib.util import find_spec
import unittest
from unittest.mock import patch

from rb import ir, numeric, record_views
from rb.dispatch import bundle
from test_fixed_record_vm import WEATHER, routes
from test_fixed_wide_vm import CUES
from test_large_records import METERS, TRAFFIC
from test_record_frames import PALETTE
from tools.check_bundle import check_bundle
from tools.check_records import check_records, inspect_records
from tools.check_writes import check_writes


STATION = WEATHER.format(width=34).replace("opaque34", "opaque34 footer:u64")
COLORS = PALETTE.replace("grow revision:u16", "revision:u16 colors:opaque256").replace(
    "tail(page)", "page.colors")
MIXED = STATION.replace("view mut selected", "account log mut owned prefix rev:u8\nview mut selected")
MIXED = MIXED.replace("accept", """view mut backup = tail(log)[slot] as Report
    backup.state = mark
endview
accept""")


@unittest.skipUnless(find_spec("z3"), "requires Z3")
class FixedRecordFrames(unittest.TestCase):
    def test_field_extent_and_literal_offsets(self):
        for optimize in (False, True):
            for index in ("slot", "0", "1"):
                source = STATION.replace("[slot]", f"[{index}]")
                row, = check_records(source, optimize, fixed_regions=True)["assignments"]
                self.assertEqual((row["index"], row["region"], row["origin"], row["capacity"]),
                                 (index, "readings", 1, 2))
                self.assertEqual((row["stride"], row["offset"], row["window"]), (17, 16, 9))
                self.assertLess(row["read_pc"], row["pcs"][0])

    def test_loop_masks_and_raw_store(self):
        report = check_records(COLORS, fixed_regions=True)
        raw, = report["word_only"]
        self.assertEqual((raw["kind"], raw["field"]), ("region", "colors"))
        previous = raw["pc"]
        for member, offset in zip(report["assignments"], (0, 1, 3, 7), strict=True):
            self.assertEqual((member["offset"], member["window"]), (offset, 0))
            self.assertLess(previous, member["read_pc"])
            previous, = member["pcs"]
            self.assertLess(member["read_pc"], previous)
        raw_only = COLORS[:COLORS.index("for slot")] + "accept\n"
        with self.assertRaisesRegex(ValueError, "no dynamic record assignments"):
            check_records(raw_only, fixed_regions=True)

    def test_suffix_and_fixed_scopes_are_separate(self):
        suffix, = check_records(MIXED)["assignments"]
        self.assertEqual(suffix["account"], "log")
        combined = check_records(MIXED, fixed_regions=True)["assignments"]
        self.assertEqual([a["account"] for a in combined], ["station", "log"])
        self.assertEqual(combined[1], suffix)
        row, = check_records(TRAFFIC, fixed_regions=True)["assignments"]
        self.assertEqual((row["index"], row["capacity"], row["read_pc"]), ("chosen", 4096, None))

    def test_only_narrow_handlers_request_implicit_reads(self):
        entries = routes(2)
        image = bundle(entries)
        words = check_bundle(entries, image, fixed_regions=True)["handlers"]
        self.assertTrue(all(h["assignments"] is None and h["scalar_reads"] is None for h in words))
        checked = check_bundle(entries, image, records=True, fixed_regions=True)["handlers"]
        by_tag = {h["selectors"][0]: h for h in checked}
        self.assertIsNone(by_tag[3]["scalar_reads"])
        load, = by_tag[7]["scalar_reads"]
        self.assertEqual(by_tag[7]["assignments"][0]["read_pc"], load["pc"])
        entries = [(3, METERS)]
        image = bundle(entries)
        with self.assertRaisesRegex(ValueError, "no dynamic sites"):
            check_bundle(entries, image, records=True, fixed_regions=True)
        explicit = check_bundle(entries, image, reads=True, records=True, fixed_regions=True)
        self.assertTrue(explicit["handlers"][0]["scalar_reads"])

    def test_linker_selects_compact_guards_per_handler(self):
        options = dict(outline=True, register_alloc=True, typed_ranges=True)
        for count, compact in ((10, False), (258, True)):
            prefix = "".join(f"require slot + 1 < {i+2}\n" for i in range(count))
            source = STATION.replace("view mut selected", prefix+"view mut selected")
            entries = [(3, source), (4, METERS)]
            report = check_bundle(entries, bundle(entries, **options), records=True,
                                  fixed_regions=True, **options)
            handlers = {h["selectors"][0]: h for h in report["handlers"]}
            blob, _ = ir.encode_typed(source, compact_predicates=compact)
            self.assertEqual(handlers[3]["ir_sha256"], sha256(blob).hexdigest())
            member, = handlers[3]["assignments"]
            read, = handlers[3]["scalar_reads"]
            self.assertEqual(member["read_pc"], read["pc"])
            self.assertIsNone(handlers[4]["scalar_reads"])

    def test_requires_corresponding_read_and_field(self):
        blob, model = ir.encode_typed(STATION)
        frames = check_writes(STATION, fixed_regions=True, reads=True)
        site, = frames["sites"]
        load, = frames["scalar_reads"]
        for wrong in ([], [dict(load, pc=site["guard"])], [dict(load, account="other")],
                      [dict(load, ir_line=load["ir_line"]+1)], [dict(load, width=4)]):
            with self.assertRaisesRegex(ValueError, "missing fixed record read"):
                inspect_records(STATION, blob, model, dict(frames, scalar_reads=wrong), fixed_regions=True)
        for wrong in (dict(site, field="other"), dict(site, header=0), dict(site, width=51)):
            with self.assertRaisesRegex(ValueError, "destination|mismatch"):
                inspect_records(STATION, blob, model, dict(frames, sites=[wrong]), fixed_regions=True)

    def test_requires_exact_capacity_address_and_field_mask(self):
        expanded = record_views.expand(STATION)
        for before, after, error in (
            ("index < 2", "index < 3", "unexpected expansion"),
            ("+ 10)", "+ 9)", "unexpected expansion"),
            ("+ 9,", "+ 8,", "displacement"),
            ("word % 72057594037927936", "word % 256", "unproved record"),
        ):
            self.assertIn(before, expanded)
            with patch.object(record_views, "expand", return_value=expanded.replace(before, after)):
                with self.assertRaisesRegex(ValueError, error):
                    check_records(STATION, fixed_regions=True)

    def test_physical_index_guard_in_both_comparison_forms(self):
        lower = numeric.lower

        def lowered(*args, **kwargs):
            kwargs["compact_predicates"] = compact
            text, layouts = lower(*args, **kwargs)
            self.assertIn(" < 2\n", text)
            return text.replace(" < 2\n", f" < {limit}\n", 1), layouts

        for compact in (False, True):
            with patch.object(numeric, "lower", lowered):
                limit = 2
                row, = check_records(STATION, fixed_regions=True)["assignments"]
                self.assertEqual(row["capacity"], 2)
                limit = 3
                with self.assertRaisesRegex(ValueError, "physical index guard|unexpected expansion"):
                    check_records(STATION, fixed_regions=True)

    def test_wide_assignments_require_both_words_and_fresh_reads(self):
        source = CUES.format(extent=82)
        blob, model = ir.encode_typed(source)
        frames = check_writes(source, fixed_regions=True, reads=True)
        first, second = frames["scalar_reads"]
        stale = dict(second, pc=first["pc"])
        with self.assertRaisesRegex(ValueError, "missing fixed record read"):
            inspect_records(source, blob, model, dict(frames, scalar_reads=[first, stale]), fixed_regions=True)
        del frames["sites"][2]
        with self.assertRaisesRegex(ValueError, "missing dynamic writes"):
            inspect_records(source, blob, model, frames, fixed_regions=True)
