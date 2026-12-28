"""Arithmetic guarantees of wide native calls with fixed account operands."""
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from test_compact_families import execute, LiteSVM, word


MAX = 2**64 - 1
FREIGHT = """program freight
checked integers
input distance:u8 allow:u8
account state signer mut owned volume:u64 bill:u128
native fn toll(x:u128, y:u128) -> u128 = x * y + 1
require state.volume <= 10000 else 701
state.bill = toll(u128(state.volume), u128(distance))
require allow == 1 else 702
accept
"""
SAMPLES = """program samples
checked integers
input replacement:u64 count:u8
account state signer mut owned reading:u64 mean:i128
native fn average(x:i128, y:i128) -> i128 = (x + 7) / y
require state.reading <= 1000000 else 711
require count > 0 else 712
let old:u64 = state.reading
state.reading = replacement
state.mean = average(i128(old), i128(count))
require count != 3 else 713
accept
"""

MIXED = """program forecast
checked integers
input limit:u128
account state signer mut owned volume:u64 present:u128 future:u128
native fn double(x:u128) -> u128 = x * 2
require state.volume <= 10000 else 721
state.present = double(u128(state.volume))
state.future = double(limit)
accept
"""

OPTS = dict(typed_ranges=True, register_alloc=True, compact_math=True, private_spills=True)


def builds(source):
    blob = ir.encode(source)
    return [compile_program(blob, **opts)[0] for opts in (
        dict(optimize=False), OPTS, dict(**OPTS, field_ranges=True))]


@unittest.skipIf(LiteSVM is None, "solders required")
class WideFlow(unittest.TestCase):
    def replay(self, images, message, initial, expected, improved=False):
        plain, control, candidate = [execute(image, message, initial) for image in images]
        self.assertEqual(plain[0], control[0])
        self.assertEqual(control[0], candidate[0])
        self.assertLessEqual(candidate[1], control[1])
        if isinstance(expected, int):
            self.assertIn(f"Custom({expected})", candidate[0][0])
            self.assertEqual(candidate[0][1], initial)
        else:
            self.assertEqual(candidate[0][:2], (None, expected))
        if improved:
            self.assertLess(len(images[2]), len(images[1]))
            self.assertLess(candidate[1], control[1])

    def test_checked_unsigned_field_product(self):
        images = builds(FREIGHT)
        for volume, distance, allow, error in ((0, 0, 1, None), (123, 12, 1, None),
                                              (10000, 255, 1, None), (10001, 255, 0, 701),
                                              (MAX, 0, 1, 701), (99, 10, 0, 702)):
            before = pack("<Q", volume)
            self.replay(images, bytes([distance, allow]), before + word(79),
                        error or before + word(volume * distance + 1), improved=not error)

    def test_signed_division_uses_captured_reading_after_mutation(self):
        images = builds(SAMPLES)
        for old, count, error in ((98765, 7, None), (1000000, 1, None), (0, 255, None),
                                  (1000001, 0, 711), (11, 0, 712), (11, 3, 713)):
            self.replay(images, pack("<QB", MAX, count), pack("<Q", old) + word(79),
                        error or pack("<Q", MAX) + word((old + 7) // count), improved=not error)

    def test_overwrite_and_zero_divisor_force_original_semantics(self):
        source = SAMPLES.replace("require count > 0 else 712\n", "").replace("i128(old)", "i128(state.reading)")
        images = builds(source)
        before = pack("<Q", 1) + word(79)
        for count in (0, 1, 2):
            self.replay(images, pack("<QB", MAX, count), before,
                        pack("<Q", MAX) + word((MAX + 7) // count) if count else 11)

    def test_second_wide_site_must_widen_shared_body_in_both_orders(self):
        a, b = MIXED.splitlines()[-3:-1]
        for source in (MIXED, MIXED.replace(a + "\n" + b, b + "\n" + a)):
            images = builds(source)
            before = pack("<Q", 7) + word(3) + word(5)
            for limit in (MAX, 1 << 80, 1 << 127):
                self.replay(images, word(limit), before,
                            pack("<Q", 7) + word(14) + word(2*limit) if limit < 1 << 127 else 11)
