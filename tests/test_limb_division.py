"""Signed regression for checked two-word quotients, remainders and rounding."""
from random import Random
from struct import pack
import unittest
from unittest.mock import patch

from rb import ir
from rb.compiler import Compiler
from rb.language import Program
from rb.profile import analyze
from test_compact_families import LiteSVM, execute, word


METER = """program meter
checked integers
input energy:u128 quantum:u128 stamp:u64
account meter signer mut owned epoch:u64 units:u128 residue:u128
require stamp > 0 else 710
meter.epoch = stamp
meter.units = energy / quantum
meter.residue = energy % quantum
require stamp != 99 else 711
accept
"""
PRESS = """program press
checked integers
input sheets:u128 batch:u64
account state signer mut owned complete:u128 loose:u128
state.complete = sheets / u128(batch)
state.loose = sheets % u128(batch)
accept
"""
ROUND = """program packaging
checked integers
input count:u128 limit:u64
account inventory signer mut owned ceil:u128 strict:u128
inventory.ceil = (count + (u128(limit) - 1)) / u128(limit)
inventory.strict = (count - 1) / u128(limit)
accept
"""
SIGNED = """program change
checked integers
input delta:i128 period:i128
account state signer mut owned quotient:i128 remainder:i128
state.remainder = delta % period
state.quotient = delta / period
accept
"""
B = 1 << 32
MASK = B**2 - 1
TOP = B**4 - 1


def build(source, compact=False, ranges=True, optimize=True):
    c = Compiler(Program(ir.encode(source)), optimize)
    c.register_alloc = True
    c.typed_ranges = ranges
    c.compact_math = compact
    return c, c.build()[0]


def pair(source):
    with patch("rb.division.direct", return_value=False):
        prior, before = build(source)
    current, after = build(source)
    return before, after, analyze(current)["max_instructions"]


def meter_cases():
    # The prefix shortcut changes at (high >> 8) == divisor.high.
    for upper in (1, B - 1, B, 2**56 - 1):
        for delta in (-1, 0, 1):
            yield ((upper * 256 + delta) << 64) + MASK, (upper << 64) + MASK
    for divisor in (0, 1, 3, B, MASK, MASK+1, MASK+2, 1 << 127, TOP):
        for amount in dict.fromkeys((0, 1, divisor, TOP)):
            yield amount, divisor
    rng = Random(492)
    for i in range(36):
        yield rng.getrandbits(128), rng.getrandbits(65 + i % 64)


def press_cases():
    # Both quotient digits can require two corrections.
    yield 9683508855931586044 * 18409361075104003803, 10628387742051002484
    for divisor in (0, 1, 3, B-1, B, B+1, 2**63, 2**63+1, MASK-1, MASK):
        for amount in (0, B, MASK, MASK+1, 1 << 127, TOP):
            yield amount, divisor
    rng = Random(218)
    for i in range(48):
        yield rng.getrandbits(128), rng.getrandbits(32 + i % 33)


class Policies(unittest.TestCase):
    def test_legacy_and_compact_images(self):
        for source in (METER, PRESS):
            for policy in (dict(compact=True), dict(ranges=False), dict(optimize=False)):
                with patch("rb.division.direct", return_value=False):
                    control = build(source, **policy)[1]
                self.assertEqual(build(source, **policy)[1], control)

    def test_word_division_uses_two_digits(self):
        compiler, _ = build(PRESS)
        self.assertEqual(sorted(compiler.repeat_bounds.values()), [1, 1])
        generic, _ = build(METER)
        self.assertEqual(sorted(generic.repeat_bounds.values()), [63, 63, 63])
        literal, _ = build(ROUND.replace("u128(limit)", "10000"))
        self.assertFalse(literal.repeat_bounds)


@unittest.skipIf(LiteSVM is None, "install solders")
class DivisionVM(unittest.TestCase):
    def replay(self, images, message, expected, size=32):
        before, after, bound = images
        self.assertLess(len(after), len(before))
        initial = bytes([41])*size
        (a, old), (b, new) = [execute(img, message, initial) for img in (before, after)]
        self.assertEqual(a, b)
        self.assertLessEqual(new, bound)
        self.assertLessEqual(new, old)
        if isinstance(expected, int):
            self.assertIn(f"Custom({expected})", b[0])
            self.assertEqual(b[1], initial)
        else:
            self.assertEqual(b[:2], (None, expected))
        return old, new

    def test_meter(self):
        images = pair(METER)
        for amount, divisor in meter_cases():
            with self.subTest(amount=amount, divisor=divisor):
                msg = word(amount)+word(divisor)+pack("<Q", 7)
                expected = pack("<Q", 7)+b"".join(map(word, divmod(amount, divisor))) if divisor else 11
                old, new = self.replay(images, msg, expected, 40)
                if divisor == amount == TOP:
                    self.assertLess(new, old)
        self.replay(images, word(TOP)+word(0)+pack("<Q", 0), 710, 40)
        self.replay(images, word(TOP)+word(MASK)+pack("<Q", 99), 711, 40)

    def test_press(self):
        images = pair(PRESS)
        for amount, divisor in press_cases():
            with self.subTest(amount=amount, divisor=divisor):
                msg = word(amount)+pack("<Q", divisor)
                expected = b"".join(map(word, divmod(amount, divisor))) if divisor else 11
                old, new = self.replay(images, msg, expected)
                if divisor and amount == TOP:
                    self.assertLess(new, old)

    def test_rounding(self):
        for constant in (None, 10000):
            images = pair(ROUND if constant is None else ROUND.replace("u128(limit)", str(constant)))
            for d in ((0, 1, B+1, 2**63, MASK) if constant is None else (constant,)):
                for n in dict.fromkeys((0, 1, d, d+1, TOP-d+1 if d else TOP, TOP)):
                    with self.subTest(count=n, limit=d):
                        expected = 11
                        if d and n and n+d-1 <= TOP:
                            expected = word((n+d-1)//d)+word((n-1)//d)
                        self.replay(images, word(n)+pack("<Q", d), expected)

    def test_signed_wrappers(self):
        images = pair(SIGNED)
        minimum = -(1 << 127)
        for n, d in ((minimum, -1), (minimum, 1), (minimum, -MASK),
                     (minimum+1, minimum), (-15, 0), (-15, 4), (15, -4), (minimum, minimum)):
            expected = 11
            if d and (n, d) != (minimum, -1):
                q = abs(n)//abs(d) * (-1 if (n < 0) != (d < 0) else 1)
                expected = word(q)+word(n-q*d)
            self.replay(images, word(n)+word(d), expected)
