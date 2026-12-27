"""Independent controls for key operations across complete dispatch images."""
from hashlib import sha256
from importlib.util import find_spec
from struct import pack_into
import unittest
from unittest.mock import patch

from rb.dispatch import bundle
from scale.collections.linked import DESK, OPTIONS, ROUTES, measure
from tools.check_bundle import _Layout, check_bundle
from tools.check_writes import decode


def reference():
    return bundle(ROUTES, **OPTIONS)


@unittest.skipUnless(find_spec("z3"), "install solver for linked verification")
class LinkedKeys(unittest.TestCase):
    def test_checked_scalar_loads(self):
        source = """program sensor
checked integers
input tag:u8 offset:u64
account sensor owned prefix header:u64
require load8(sensor, offset) != 255 else 20
require load16(sensor, offset) != 255 else 21
require load32(sensor, offset) != 255 else 22
require load64(sensor, offset) != 255 else 23
require load16(sensor, 6) != 255 else 24
accept
"""
        routes = [(17, source)]
        for alloc in (False, True):
            opts = dict(register_alloc=alloc, typed_ranges=True, decode_first=True)
            image = bundle(routes, **opts)
            with self.assertRaisesRegex(ValueError, "no dynamic"):
                check_bundle(routes, image, **opts)
            handler, = check_bundle(routes, image, reads=True, **opts)["handlers"]
            reads = handler["scalar_reads"]
            self.assertEqual([r["width"] for r in reads], [1, 2, 4, 8, 2])
            self.assertEqual([r["kind"] for r in reads], ["guarded"]*4 + ["prefix"])
            for read in reads:
                for pc in range(read["start"], read["pc"]+1):
                    damaged = bytearray(image)
                    damaged[120+8*pc+1] ^= 1
                    with self.assertRaisesRegex(ValueError, "unexpected instruction"):
                        check_bundle(routes, bytes(damaged), reads=True, **opts)
            damaged = bytearray(image)
            pack_into("<BBhi", damaged, 120, 0x05, 0, reads[0]["pc"]-1, 0)
            with self.assertRaisesRegex(ValueError, "external jump into scalar"):
                check_bundle(routes, bytes(damaged), reads=True, **opts)

    def test_dispatch_and_mapped_status(self):
        for long in (False, True):
            for ranges in (False, True):
                opts = dict(OPTIONS, long_dispatch=long, typed_ranges=ranges, decode_first=True,
                            errors={"custom.91": "InvalidArgument", "custom.93": 0})
                image = bundle(ROUTES, **opts)
                report = check_bundle(ROUTES, image, **opts)
                self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
                handler, = report["handlers"]
                self.assertEqual(handler["selectors"], [3, 20])
                loop, write, read = handler["key_sites"]
                self.assertEqual(loop["kind"], "pointer" if ranges else "counter")
                self.assertEqual([len(s["loads"]) for s in (loop, read)], [4, 4])
                self.assertEqual(len(write["stores"]), 4)
                self.assertEqual(write["offset"], 8)
                self.assertEqual(handler["sites"][0]["header"], 264)
                self.assertLess(read["end"], handler["sites"][0]["pc"])

    def test_outlined_calibration_and_remap(self):
        from test_outline import calibration
        text = calibration("u128").replace("scale:u64", "scale:u64 i:u8")
        text = text.replace("factor:u128", "factor:u128 samples:pubkey[3]\naccount probe signer")
        text = text.replace("accept", "sensor.samples[i] = probe.key\naccept")
        routes = [(81, text)]
        opts = dict(outline=True, repeats=True, long_dispatch=True)
        image = bundle(routes, **opts)
        report = check_bundle(routes, image, **opts)
        handler, = report["handlers"]
        self.assertTrue(handler["outlined"])
        self.assertTrue(report["flow"]["shared_entries"])
        site, = handler["key_sites"]
        self.assertTrue(all(decode(image)[i][0] == 0x7b for i in site["stores"]))
        place = _Layout.place

        def gap(layout, source, start, size, retained):
            retained.pop(next(i for i, j in retained.items() if j + start == site["stores"][0]))
            place(layout, source, start, size, retained)

        with patch.object(_Layout, "place", gap), self.assertRaisesRegex(ValueError, "split"):
            check_bundle(routes, image, **opts)

    def test_shared_native_tail(self):
        desk = DESK.replace("require n ==", """native fn norm(a:u64, b:u64) -> u64 = a / b
let normalized:u64 = norm(at, 8)
require normalized <= 8 else 104
require n ==""")
        routes = [(21, desk), (22, desk.replace("else 104", "else 105"))]
        for share in (True, False):
            opts = dict(share=share)
            image = bundle(routes, **opts)
            report = check_bundle(routes, image, **opts)
            flow = report["flow"]
            self.assertEqual(len(flow["function_entries"]), 1 if share else 2)
            self.assertEqual(len(flow["calls"]), 2)
            pc, target = flow["calls"][0]
            corrupt = bytearray(image)
            pack_into("<i", corrupt, 120+8*pc+4, target-pc)
            with self.assertRaisesRegex(ValueError, "outside linked entry"):
                check_bundle(routes, bytes(corrupt), **opts)

    def test_admission_and_control_flow(self):
        image = reference()
        handler, = check_bundle(ROUTES, image, **OPTIONS)["handlers"]
        loop, store, read = handler["key_sites"]
        for pc, byte in ((loop["end"]-2, 4), (loop["loads"][0], 2),
                         (store["pc"]+1, 4), (store["stores"][-1], 2), (read["loads"][-1], 1)):
            damaged = bytearray(image)
            damaged[120 + 8*pc + byte] ^= 1
            with self.assertRaisesRegex(ValueError, "unexpected instruction"):
                check_bundle(ROUTES, bytes(damaged), **OPTIONS)
        for pc in (loop["loads"][-1], store["stores"][0], read["loads"][1]):
            for op, src, off, imm in ((0x05, 0, pc-1, 0), (0x85, 0x10, 0, pc-1)):
                damaged = bytearray(image)
                pack_into("<BBhi", damaged, 120, op, src, off, imm)
                with self.assertRaisesRegex(ValueError, "external jump"):
                    check_bundle(ROUTES, bytes(damaged), **OPTIONS)
        bad = [(3, DESK.replace("= member.key\nrequire", "= shelf.borrowers[n]\nrequire"))]
        with self.assertRaises(ValueError):
            check_bundle(bad, bundle(bad))
        with self.assertRaisesRegex(ValueError, "differs from link recipe"):
            check_bundle([(2, DESK), (20, DESK)], image, **OPTIONS)

    @unittest.skipUnless(find_spec("solders"), "install VM for signed replays")
    def test_exact_first_error_and_rollback(self):
        runs = measure()
        self.assertEqual(len(runs["cases"]), 17)
        self.assertLess(runs["pointer"]["cu"][7], runs["counter"]["cu"][7])
