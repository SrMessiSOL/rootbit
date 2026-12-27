"""Use Python integers as a word-independent multiplication and division oracle."""
from itertools import product
from random import Random
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from test_compact_families import LiteSVM, execute, word


METER = """program meter
checked integers
input tag:u8 elapsed:u64 units:u64
account ledger signer mut owned reading:u128 revision:u64
ledger.reading = u128(units) * u128(elapsed)
require tag != 2 else 71
accept
"""
SHARE = """program allocate
checked integers
input tag:u8 total:u64 denominator:u64
account parcel signer mut owned weight:u64 credit:u64
parcel.credit = u64(u128(total) * u128(parcel.weight) / u128(denominator))
require tag != 2 else 72
accept
"""

OPTIONS = dict(typed_ranges=True, register_alloc=True, word_proofs=True)
MAX = (1 << 64) - 1
EDGE = (0, 1, (1 << 31) + 1, (1 << 32) - 1, 1 << 32, 1 << 63, MAX)


def images(source):
    blob = ir.encode(source)
    return (compile_program(blob, False)[0], compile_program(blob, **OPTIONS)[0],
            compile_program(blob, **OPTIONS, wide_ratio=True)[0])


class WidePolicy(unittest.TestCase):
    def test_explicit_typed_option(self):
        for src in (METER, SHARE):
            blob = ir.encode(src)
            with self.assertRaisesRegex(ValueError, "wide ratio"):
                compile_program(blob, wide_ratio=True)
            with self.assertRaisesRegex(ValueError, "wide ratio"):
                bundle([(1, src)], typed_ranges=True, wide_ratio=1)
            for fn, arg in ((compile_program, blob), (bundle, [(1, src)])):
                control = fn(arg, **OPTIONS)
                self.assertEqual(control, fn(arg, **OPTIONS, wide_ratio=False))
                self.assertNotEqual(control, fn(arg, **OPTIONS, wide_ratio=True))

    def test_mixed_rounding_still_emits_all_modes(self):
        mixed = SHARE.replace("require tag", """parcel.weight = u64((u128(total) * u128(parcel.weight) + (u128(denominator) - 1)) / u128(denominator))
require tag""")
        _, control, candidate = images(mixed)
        self.assertEqual(control, candidate)


@unittest.skipIf(LiteSVM is None, "solders required")
class SignedProducts(unittest.TestCase):
    def check(self, builds, message, initial, expected, error=None):
        (a, _), (b, before), (c, after) = (execute(image, message, initial) for image in builds)
        self.assertEqual(a, b)
        self.assertEqual(b, c)
        self.assertLessEqual(after, before)
        self.assertEqual(c[1], initial if error else expected)
        if error:
            self.assertIn(f"Custom({error})", c[0])
        else:
            self.assertIsNone(c[0])
        return before, after

    def test_both_cross_terms_and_carry(self):
        builds = images(METER)
        self.assertLess(len(builds[2]), len(builds[1]))
        initial = b"x"*24
        rng = Random(7641)
        pairs = [*product(EDGE, repeat=2), *((rng.getrandbits(64), rng.getrandbits(64)) for _ in range(32))]
        for x, y in pairs:
            with self.subTest(x=x, y=y):
                before, after = self.check(builds, pack("<BQQ", 1, x, y), initial,
                                           word(x*y) + initial[16:])
                self.assertLess(after, before)
        self.check(builds, pack("<BQQ", 2, MAX, MAX), initial, None, 71)

    def test_account_ratio_and_error_priority(self):
        builds = images(SHARE)
        self.assertLess(len(builds[2]), len(builds[1]))
        for x, y in product(EDGE, repeat=2):
            initial = pack("<QQ", y, 23)
            for d in (max(1, x, y), min(MAX, max(x, y) + 1)):
                before, after = self.check(builds, pack("<BQQ", 1, x, d), initial, pack("<QQ", y, x*y//d))
                self.assertLess(after, before)
        for d in (0, 1, MAX-1, MAX):
            self.check(builds, pack("<BQQ", 2, MAX, d), pack("<QQ", MAX, 8), None,
                       72 if d == MAX else 11)
