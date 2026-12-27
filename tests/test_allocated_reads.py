"""Check the exact register consumed immediately after each scalar bounds guard."""
from importlib.util import find_spec
from struct import pack_into
import unittest

from rb.dispatch import bundle
from tools.check_bundle import check_bundle
from tools.check_writes import decode


STATION = """program weather_station
checked integers
record Sample low:u64 high:u64 marker:opaque8
input tag:u8 idx:u64
account station owned prefix version:u64
view item = tail(station)[idx] as Sample
    let low:u64 = item.low
    let high:u64 = item.high
    require low <= high else 8012
endview
accept
"""


@unittest.skipUnless(find_spec("z3"), "requires z3-solver")
class AllocatedReads(unittest.TestCase):
    def site(self, allocated):
        routes = [(0, STATION)]
        flags = dict(register_alloc=allocated, typed_ranges=True, decode_first=True)
        image = bundle(routes, **flags)

        def inspect(data):
            handler, = check_bundle(routes, bytes(data), reads=True, **flags)["handlers"]
            return handler["scalar_reads"]

        first, second = inspect(image)
        self.assertEqual([first["kind"], second["kind"]], ["guarded", "guarded"])
        code = decode(image)
        pc = first["pc"] - 2
        reg = code[pc][1]
        self.assertEqual(code[pc+1], (0x0f, 4, reg, 0, 0))
        self.assertEqual(reg != 2, allocated)
        return image, pc, inspect

    def test_guard_and_add_must_agree(self):
        image, pc, inspect = self.site(True)
        for replacement in ((0x0f, 0x24), (0xb7, 9), (0x7b, 0x9a), (0x05, 0)):
            with self.subTest(replacement=replacement):
                copy = bytearray(image)
                pack_into("<BB", copy, 120 + 8*(pc+1), *replacement)
                with self.assertRaisesRegex(ValueError, "unexpected instruction"):
                    inspect(copy)

    def test_register_classes_and_allocation_policy(self):
        for allocated in (False, True):
            image, pc, inspect = self.site(allocated)
            for reg in ((3, 4, decode(image)[pc-4][2], 10, 15) if allocated else (9,)):
                with self.subTest(reg=reg):
                    copy = bytearray(image)
                    copy[121 + 8*pc] = 0x30 | reg
                    copy[121 + 8*(pc+1)] = (reg << 4) | 4
                    with self.assertRaisesRegex(ValueError, "invalid scalar offset register"):
                        inspect(copy)

    def test_no_entry_after_comparison(self):
        image, pc, inspect = self.site(True)
        code = decode(image)
        branch = next(i for i in range(pc-6) if code[i][0] in (0x15, 0x55))
        copy = bytearray(image)
        pack_into("<h", copy, 122 + 8*branch, pc - branch)
        with self.assertRaisesRegex(ValueError, "external jump into scalar read"):
            inspect(copy)
