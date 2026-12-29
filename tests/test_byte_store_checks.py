"""A fixed u8 assignment must certify exactly one byte, including the last."""

from hashlib import sha256
from importlib.util import find_spec
from struct import pack_into
import unittest
from unittest.mock import patch

from rb import ir, record_views
from rb.dispatch import bundle
from test_fixed_record_frames import COLORS
from test_fixed_record_vm import WEATHER
from tools.check_bundle import check_bundle
from tools.check_writes import decode, entrances, store_proof


STATION = WEATHER.format(width=34).replace("opaque34", "opaque34 footer:u64")
OPTIONS = dict(byte_stores=True, typed_ranges=True, register_alloc=True, store_bounds=True)


class BytePolicy(unittest.TestCase):
    def test_opt_in_and_internal_encoding(self):
        routes = [(7, STATION)]
        for options in (dict(byte_stores=1, typed_ranges=True), dict(byte_stores=True)):
            with self.assertRaisesRegex(ValueError, "byte stores require"):
                bundle(routes, **options)
        ordinary = ir.encode(STATION)
        self.assertEqual(ordinary, ir.encode_typed(STATION, byte_stores=False)[0])
        binary = ir.encode_typed(STATION, byte_stores=True)[0]
        self.assertEqual(ir.header(binary)[1], ir.CHECKED | ir.BYTE_STORE)
        self.assertFalse(ir.header(ordinary)[1] & ir.BYTE_STORE)
        # A wide header with the capability cleared must not be accepted.
        with self.assertRaises(ValueError):
            ir.decode(binary[:4] + bytes([ir.CHECKED, 0]) + binary[6:])
        with self.assertRaisesRegex(ValueError, "inconsistent byte store capability"):
            ir.decode(binary[:6] + ordinary[5:])
        raw = STATION.replace("selected.state = mark",
                              "__rbi_view_store8(station.readings, 0, mark)")
        with self.assertRaises(ValueError):
            bundle([(7, raw)], **OPTIONS)

    def test_non_byte_and_dynamic_views_keep_their_bytes(self):
        tail = STATION.replace("code:u8 readings:opaque34 footer:u64", "prefix code:u8")
        tail = tail.replace("station.readings[", "tail(station)[")
        word = STATION.replace("selected.state = mark", "selected.level = u64(mark)")
        for source in (tail, word):
            with self.subTest(account=source):
                control = bundle([(7, source)], typed_ranges=True)
                self.assertEqual(control, bundle([(7, source)], typed_ranges=True, byte_stores=True))


@unittest.skipUnless(find_spec("z3"), "requires Z3")
class ByteStoreChecks(unittest.TestCase):
    def test_byte_word_and_raw_stores_do_not_share_a_certificate(self):
        routes = [(7, COLORS.replace("input count:", "input tag:u8 count:"))]
        report = check_bundle(routes, bundle(routes, **OPTIONS), records=True, fixed_regions=True, **OPTIONS)
        handler, = report["handlers"]
        raw, *sites = handler["sites"]
        self.assertNotIn("store_bytes", raw)
        self.assertEqual([s.get("store_bytes", 8) for s in sites], [1, 8, 8, 1])
        self.assertEqual([f["kind"] for f in handler["assignments"]], ["u8", "u16", "u32", "u8"])
        for f, site in zip(handler["assignments"], sites, strict=True):
            self.assertEqual(f["pcs"], [site["pc"]])
            self.assertEqual(f["read_pc"] is None, f["kind"] == "u8")

    def test_checked_last_byte_and_literal_indices(self):
        for index in ("slot", "0", "1"):
            for registers in (False, True):
                routes = [(7, STATION.replace("[slot]", f"[{index}]"))]
                options = dict(OPTIONS, register_alloc=registers)
                image = bundle(routes, **options)
                report = check_bundle(routes, image, records=True, fixed_regions=True, **options)
                self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
                handler, = report["handlers"]
                site, = handler["sites"]
                field, = handler["assignments"]
                self.assertEqual((field["index"], field["origin"], field["capacity"]), (index, 1, 2))
                self.assertEqual((field["stride"], field["offset"], field["window"]), (17, 16, 16))
                self.assertIsNone(field["read_pc"])
                self.assertEqual((site["store_bytes"], field["pcs"]), (1, [site["pc"]]))
                self.assertEqual(image[120 + 8*site["pc"]], 0x73)

    def test_check_the_actual_guard_displacement_and_store_width(self):
        routes = [(7, STATION)]
        options = dict(OPTIONS, store_bounds=False)
        image = bundle(routes, **options)
        for scope in (dict(records=True), dict(fixed_regions=True)):
            with self.assertRaisesRegex(ValueError, "require fixed record checks"):
                check_bundle(routes, image, **scope, **options)
        report = check_bundle(routes, image, records=True, fixed_regions=True, **options)
        site, = report["handlers"][0]["sites"]
        # The field starts at account offset 1. Using 88 instead of 89
        # would write the preceding byte. A 34-byte region ends at 33.
        for pc, field, fmt, value, why in (
            (site["pc"], 0, "B", 0x7b, "unexpected instruction"),
            (site["pc"], 2, "<h", 88, "unproved region frame"),
            (site["guard"], 4, "<i", 34, "unproved region frame"),
            (site["guard"], 4, "<i", 26, "unproved region frame"),
        ):
            changed = bytearray(image)
            pack_into(fmt, changed, 120 + 8*pc + field, value)
            with self.assertRaisesRegex(ValueError, why):
                check_bundle(routes, bytes(changed), records=True, fixed_regions=True, **options)

    def test_exact_last_byte_needs_the_surviving_index_bound(self):
        routes = [(7, STATION)]
        opts = dict(OPTIONS, compact_predicates=True, decode_first=True)
        image = bundle(routes, **opts)
        report = check_bundle(routes, image, records=True, fixed_regions=True, **opts)
        handler, = report["handlers"]
        site, = handler["sites"]
        self.assertIsNone(site["guard"])
        self.assertEqual(site["proof"]["max_offset"], 33)
        self.assertEqual(site["proof"]["capacity"], 2)
        code = decode(image)
        start, address = handler["start"], site["address_pc"]
        incoming = entrances(code)
        self.assertEqual(code[site["proof"]["index_guard"]][:3], (0x35, 2, 0))
        with self.assertRaisesRegex(ValueError, "unproved store offset"):
            store_proof(code, start, address, incoming, 33, store_bytes=1)
        with self.assertRaisesRegex(ValueError, "unproved store offset"):
            store_proof(code, start, address, incoming, 34, store_bytes=8)
        with self.assertRaisesRegex(ValueError, "alternate entry"):
            store_proof(code, start, address, {**incoming, address: [start]}, 34, store_bytes=1)

    def test_wrong_member_even_if_recompilation_repeats_the_error(self):
        routes = [(7, STATION)]
        expanded = record_views.expand(STATION, byte_stores=True)
        self.assertIn("+ 16,", expanded)
        with patch.object(record_views, "expand", return_value=expanded.replace("+ 16,", "+ 15,")):
            image = bundle(routes, **OPTIONS)
            with self.assertRaisesRegex(ValueError, "wrong record displacement"):
                check_bundle(routes, image, records=True, fixed_regions=True, **OPTIONS)
