"""An unproved word offset must keep its original guard and error 13.

In a field of 32 bytes, 24 is the last valid start. A fourth word
shifted by a single byte or a path that increments 24 still needs the
guard. A runtime suffix has no fixed extent even with a bounded index.
"""

from importlib.util import find_spec
import unittest

from rb.dispatch import bundle
from tools.check_bundle import check_bundle
from tools.check_writes import decode


HEADER = """program stencil
checked integers
input tag:u8 offset:u64 ink:u64
account sheet mut owned edition:u8 slots:opaque32
"""
ARBITRARY = HEADER + """store64(sheet.slots, offset, ink)
accept
"""
ALIGNED = HEADER + """let cursor:u64 = offset
require cursor < 4
store64(sheet.slots, cursor * 8, ink)
accept
"""
SHIFTED = ALIGNED.replace("cursor * 8", "cursor * 8 + 1")
JOIN = HEADER + """var head:u64 = offset
require head < 25
if ink == 1
    head = head + 1
end
store64(sheet.slots, head, 17)
accept
"""
SUFFIX = """program stencil
checked integers
input tag:u8 offset:u64 ink:u64
account sheet mut owned prefix edition:u8
require offset < 25
store64(tail(sheet), offset, ink)
accept
"""


class StoreFallback(unittest.TestCase):
    def test_typed_ranges_required(self):
        with self.assertRaises(ValueError):
            bundle([(3, ARBITRARY)], store_bounds=True)

    @unittest.skipUnless(find_spec("z3"), "install z3-solver for write checks")
    def test_checker_requires_explicit_fixed_regions(self):
        # A second handler with a tail would otherwise be enough for a
        # successful report even if the checker skipped all fixed writes.
        routes = [(3, ARBITRARY), (4, SUFFIX)]
        opts = dict(typed_ranges=True, store_bounds=True)
        image = bundle(routes, **opts)
        check_bundle(routes, image, fixed_regions=True, **opts)
        with self.assertRaises(ValueError):
            check_bundle(routes, image, **opts)

    @unittest.skipUnless(find_spec("z3"), "install z3-solver for write checks")
    def test_aligned_control_has_a_proof(self):
        # Check that both profiles actually exercise the optimization before
        # testing the one-byte shift and outlining fallbacks.
        routes = [(3, ALIGNED)]
        for registers in (False, True):
            opts = dict(typed_ranges=True, register_alloc=registers, decode_first=True, store_bounds=True)
            image = bundle(routes, **opts)
            site, = check_bundle(routes, image, fixed_regions=True, **opts)["handlers"][0]["sites"]
            self.assertEqual(site["proof"]["max_offset"], 24)

    @unittest.skipUnless(find_spec("z3"), "install z3-solver for write checks")
    def test_unproved_stores_keep_original_guards(self):
        for label, source in (("arbitrary", ARBITRARY), ("shifted", SHIFTED),
                              ("join", JOIN), ("suffix", SUFFIX),
                              ("outline", ALIGNED)):
            for registers in (False, True):
                with self.subTest(case=label, register_alloc=registers):
                    routes = [(3, source)]
                    opts = dict(typed_ranges=True, register_alloc=registers,
                                decode_first=True, outline=label == "outline")
                    baseline = bundle(routes, **opts)
                    image = bundle(routes, store_bounds=True, **opts)
                    self.assertEqual(image, baseline)
                    report = check_bundle(routes, image, fixed_regions=True, store_bounds=True, **opts)
                    site, = report["handlers"][0]["sites"]
                    self.assertNotIn("proof", site)
                    code = decode(image)
                    if label == "suffix":
                        self.assertEqual(site["kind"], "word")
                        # The two suffix checks enforce the minimum length and
                        # compare the unsigned offset with the remaining bytes.
                        guards = [i for i, insn in enumerate(code[:site["pc"]])
                                  if insn[:3] == (0x2D, 2, 3)]
                        guard, = guards
                        self.assertEqual(code[guard-2][:3], (0xA5, 3, 0))
                        self.assertEqual(code[guard-1], (0x17, 3, 0, 0, 9))
                    else:
                        self.assertEqual(site["kind"], "region")
                        guard = site["guard"]
                        self.assertEqual(code[guard][:3], (0x25, 2, 0))
                        self.assertEqual(code[guard][4], 24)
                    fail = guard + 1 + code[guard][3]
                    self.assertEqual(code[fail:fail+2], [(0xB7, 0, 0, 0, 13), (0x95, 0, 0, 0, 0)])
