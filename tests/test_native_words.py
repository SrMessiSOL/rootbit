"""Successful native return ranges drive optional two-digit u128 division."""
from random import Random
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from test_compact_families import LiteSVM, execute, word


FREIGHT = """program freight
checked integers
input cargo:u128 tier:u64
account manifest signer mut owned packs:u128 spare:u128
native fn width(n:u64) -> u64 = n % 4294967296 + 1
let size:u64 = width(tier)
manifest.packs = cargo / u128(size)
manifest.spare = cargo % u128(size)
accept
"""
METER = """program tariff
checked integers
input meter:u128 period:u64 count:u64
account state signer mut owned total:u128 stamp:u64
require period <= 4294967296 else 712
require count <= 4 else 713
for i in 0..4
    if i < count
        state.stamp = i
        state.total = meter / u128(period)
    end
done
accept
"""
B = 1 << 32
MAX = (1 << 64) - 1
TOP = (1 << 128) - 1


def images(source, compact=True):
    blob = ir.encode(source)
    return [compile_program(blob, register_alloc=True, typed_ranges=True, compact_math=compact,
                            word_proofs=option)[0] for option in (False, True)]


def capacity(n):
    return METER.replace("count <= 4", f"count <= {n}").replace("..4", f"..{n}")


class Limits(unittest.TestCase):
    def test_unknown_and_invalidated_bounds_keep_full_width(self):
        check = "require period <= 4294967296 else 712"
        for src in (METER.replace("4294967296", "4294967297"),
                    METER.replace(check, "if count == 0\n    "+check+"\nend"),
                    METER.replace(check, "var width:u64 = 1\nrequire width <= 4294967296 else 712\n"
                                         "width = period").replace("u128(period)", "u128(width)"),
                    METER.replace("u128(period)", "u128(state.stamp)")):
            for compact in (False, True):
                control, candidate = images(src, compact)
                self.assertEqual(candidate, control)

    def test_capacity_boundary(self):
        self.assertEqual(list(map(len, images(capacity(4)))), list(map(len, images(capacity(65535)))))
        with self.assertRaisesRegex(ValueError, "loop bound"):
            images(capacity(65536))


@unittest.skipIf(LiteSVM is None, "install solders")
class SignedDivision(unittest.TestCase):
    def compare(self, builds, message, initial, want):
        control, candidate = builds
        self.assertLess(len(candidate), len(control))
        (old, before), (new, after) = [execute(img, message, initial) for img in builds]
        self.assertEqual(new, old)
        self.assertLessEqual(after, before)
        if type(want) is int:
            self.assertIn(f"Custom({want})", new[0])
            self.assertEqual(new[1], initial)
        else:
            self.assertEqual(new[:2], (None, want))
        return before - after

    def test_native_divisor_boundary_and_remainder(self):
        rng = Random(3345)
        cases = [(n, tier) for n in (0, MAX, MAX+1, TOP-1, TOP)
                 for tier in (0, 1, 6, B-2, B-1, MAX)]
        cases += [(rng.getrandbits(128), rng.getrandbits(64)) for _ in range(24)]
        for compact in (False, True):
            builds = images(FREIGHT, compact)
            for amount, tier in cases:
                quotient, remainder = divmod(amount, tier % B + 1)
                gain = self.compare(builds, word(amount)+pack("<Q", tier), bytes(32),
                                    word(quotient)+word(remainder))
                self.assertGreater(gain, 0)

    def test_bound_on_success_does_not_erase_native_error(self):
        source = FREIGHT.replace("n %", "(n + 1) %")
        for compact in (False, True):
            builds = images(source, compact)
            self.compare(builds, word(TOP)+pack("<Q", MAX), bytes(range(32)), 11)
            self.compare(builds, word(TOP)+pack("<Q", 4), bytes(range(32)),
                         word(TOP//6)+word(TOP%6))

    def test_loop_capacity_work_and_rollback(self):
        initial = bytes(range(24))
        for compact in (False, True):
            for bound in (4, 1000):
                builds = images(capacity(bound), compact)
                for period, count, expected in (
                        (0, 0, initial), (0, 1, 11), (B+1, bound+1, 712), (5, bound+1, 713),
                        (B, 1, word(TOP//B)+pack("<Q", 0)),
                        (7, bound, word(TOP//7)+pack("<Q", bound-1))):
                    gain = self.compare(builds, word(TOP)+pack("<QQ", period, count), initial, expected)
                    if period == 7:
                        self.assertGreater(gain, 0)
