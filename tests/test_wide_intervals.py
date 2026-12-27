"""Check 128-bit guard implications through complete signed VM transactions.

A successful bound on the full unsigned value can justify word division.
The low limb alone does not inherit that bound if the interval crosses a
word boundary. Keep signed ordering, first errors and late rollback intact.
"""
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from test_compact_families import LiteSVM, execute, word


BASE = 1 << 64
RATIONS = """program rations
checked integers
input stock:u128
account state signer mut owned weeks:u64 left:u64
require stock <= 1000 else 7001
state.weeks = u64(stock / 7)
state.left = u64(stock % 7)
accept
"""
CLOCK = """program clock
checked integers
input ticks:u128 hz:u128
account state signer mut owned seconds:u64 fraction:u64
state.seconds = 99
require ticks < 18446744073709551616 else 7002
require hz <= 65535 else 7003
require hz > 0 else 7004
state.seconds = u64(ticks / hz)
state.fraction = u64(ticks % hz)
accept
"""


@unittest.skipIf(LiteSVM is None, "solders required")
class WideIntervals(unittest.TestCase):
    def compare(self, source, cases, *, size=16, gain=False):
        blob = ir.encode(source)
        initial = bytes([57]) * size
        for compact in (False, True):
            images = [compile_program(blob, compact_math=compact, register_alloc=compact,
                                      typed_ranges=enabled)[0] for enabled in (False, True)]
            if gain:
                self.assertLess(len(images[1]), len(images[0]))
            for message, expected in cases:
                (before, old), (after, new) = (execute(image, message, initial) for image in images)
                self.assertEqual(before, after)
                self.assertLessEqual(new, old)
                if isinstance(expected, int):
                    self.assertIn(f"Custom({expected})", after[0])
                    self.assertEqual(after[1], initial)
                else:
                    self.assertEqual(after[:2], (None, expected))
                    if gain:
                        self.assertLess(new, old)

    def test_fixed_denominator(self):
        cases = [(word(x), pack("<QQ", *divmod(x, 7)) if x <= 1000 else 7001)
                 for x in (0, 1, 6, 7, 999, 1000, 1001, BASE, BASE**2 - 1)]
        self.compare(RATIONS, cases, gain=True)

    def test_two_wide_inputs_and_ordered_rejections(self):
        cases = [(word(ticks) + word(hz), pack("<QQ", *divmod(ticks, hz)))
                 for ticks, hz in ((0, 1), (10, 3), (BASE-1, 1), (BASE-1, 65535))]
        cases.extend((word(ticks) + word(hz), code) for ticks, hz, code in (
            (BASE, 0, 7002), (BASE+1, BASE, 7002), (0, BASE, 7003),
            (BASE-1, 65536, 7003), (BASE-1, 0, 7004)))
        self.compare(CLOCK, cases, gain=True)

    def test_high_word_can_vary_within_the_interval(self):
        source = """program boundary
checked integers
input count:u128
account state signer mut owned first:u64 second:u64
require count <= 18446744073709551621 else 7005
state.first = u64(count)
state.second = u64(count) + 1
accept
"""
        self.compare(source, [(word(BASE-2), pack("<QQ", BASE-2, BASE-1)),
                              (word(BASE-1), 11), (word(BASE), 11),
                              (word(BASE+5), 11), (word(BASE+6), 7005)])

    def test_wide_dividend_with_one_word_divisor_still_rejects_zero(self):
        source = """program conversion
checked integers
input total:u128 unit:u64
account state signer mut owned whole:u128 residual:u128
state.whole = 77
state.residual = total % u128(unit)
state.whole = total / u128(unit)
accept
"""
        cases = [(word(BASE) + pack("<Q", 0), 11)]
        for total, unit in ((0, 1), (BASE-1, 1), (BASE, 3), (BASE**2-1, 2**32),
                            (BASE**2-1, BASE-1), (BASE**2-1, BASE-2),
                            (2**127 + 1, 2**63 + 13)):
            q, r = divmod(total, unit)
            cases.append((word(total) + pack("<Q", unit), word(q) + word(r)))
        self.compare(source, cases, size=32, gain=True)

    def test_signed_order_never_bounds_the_magnitude(self):
        source = """program midpoint
checked integers
input delta:i128
account state signer mut owned quotient:i128 remainder:i128
require delta <= 1000 else 7006
state.quotient = delta / 7
state.remainder = delta % 7
accept
"""
        cases = [(word(1001), 7006)]
        for x in (-(2**127), -BASE-1, -8, -1, 0, 1000):
            q = abs(x) // 7 * (-1 if x < 0 else 1)
            cases.append((word(x), word(q) + word(x - q*7)))
        self.compare(source, cases, size=32)

    def test_mutable_word_pair_cannot_reuse_the_guard(self):
        source = """program replacement
checked integers
input x:u128 y:u128
account state signer mut owned amount:u128 result:u128
var current:u128 = x
require current <= 1000 else 7007
current = y
state.amount = current / 7
state.result = current % 7
accept
"""
        cases = [(word(1001) + word(10), 7007)]
        for x, y in ((0, BASE), (1, BASE**2-1), (1000, 7)):
            q, r = divmod(y, 7)
            cases.append((word(x) + word(y), word(q) + word(r)))
        self.compare(source, cases, size=32)
