"""Identical signed receipts for bounded wide division and its conservative fallback."""
import ast
from struct import pack
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from rb import ir
from rb.compiler import compile_program
from rb.division import single_word
from test_compact_families import LiteSVM, execute, word


MAX = 2**64 - 1
BATCH = """program batching
checked integers
input total:u64 count:u64
account state signer mut owned groups:u128 spare:u128
require count > 0 else 8001
let unit:u128 = u128(count)
state.groups = u128(total) / unit
state.spare = u128(total) % unit
accept
"""
CALIBRATION = """program calibration
checked integers
input energy:u64 hours:u64
account state signer mut owned average:i128 residual:i128
require hours > 0 else 7002
let change:i128 = -i128(energy)
state.average = change / i128(hours)
state.residual = change % i128(hours)
accept
"""


class WordObligations(unittest.TestCase):
    def test_refuse_partial_facts_or_effects(self):
        limits = dict(x=(0, MAX), high=(0, 1), d=(1, MAX), z=(0, 0))
        c = SimpleNamespace(intervals=SimpleNamespace(ranges=limits))
        for operands in ("x, high, d, 0", "x, 0, x, 0", "x, 0, d, high",
                         "x, 0, 0, 0", "x, 0, mutable, 1", "x, state.amount, d, 0",
                         "x / 0, 0, d, 1", "x, 0, d, x + 1", "x, 0, 0, -1"):
            node = ast.parse(f"__rb17remhi({operands})", mode="eval").body
            self.assertFalse(single_word(c, node, {}, 0), operands)
        node = ast.parse("__rb17quot(x, z, d, z)", mode="eval").body
        self.assertFalse(single_word(c, node, {"d": -8}, 0))
        c.intervals = None
        self.assertFalse(single_word(c, node, {}, 0))

    def test_explicit_profile_only(self):
        blob = ir.encode(BATCH)
        for flags in ({}, {"compact_math": True}, {"typed_ranges": True, "optimize": False}):
            with patch("rb.division.single_word", return_value=False):
                prior = compile_program(blob, **flags)
            self.assertEqual(prior, compile_program(blob, **flags))


@unittest.skipIf(LiteSVM is None, "solders required")
class WordDivisionVM(unittest.TestCase):
    def compare(self, source, cases, *, smaller):
        blob = ir.encode(source)
        initial = bytes([23]) * 32
        for compact in (False, True):
            policy = dict(compact_math=compact, register_alloc=compact, typed_ranges=True)
            with patch("rb.division.single_word", return_value=False):
                baseline = compile_program(blob, **policy)[0]
            candidate = compile_program(blob, **policy)[0]
            if smaller:
                self.assertLess(len(candidate), len(baseline))
            else:
                self.assertEqual(candidate, baseline)
            for message, expected in cases:
                before, after = [execute(image, message, initial) for image in (baseline, candidate)]
                self.assertEqual(before[0], after[0])
                self.assertLessEqual(after[1], before[1])
                if isinstance(expected, int):
                    self.assertIn(f"Custom({expected})", after[0][0])
                    self.assertEqual(after[0][1], initial)
                else:
                    self.assertEqual(after[0][:2], (None, expected))
                    if smaller:
                        self.assertLess(after[1], before[1])

    def test_division_and_remainder_with_signed_rounding(self):
        for source, sign, error in ((BATCH, 1, 8001), (CALIBRATION, -1, 7002)):
            cases = [(pack("<QQ", 7, 0), error)]
            for x, d in ((0, 1), (2, 5), (7, 3), (MAX, 1), (MAX, 2**32),
                         (MAX, MAX - 1), (MAX, MAX)):
                q, r = divmod(x, d)
                cases.append((pack("<QQ", x, d), word(sign*q) + word(sign*r)))
            self.compare(source, cases, smaller=True)

    def test_wider_divisor_and_zero_low_limb(self):
        for d in (2**64, 2**64 + 1, 2**128 - 1):
            self.compare(BATCH.replace("u128(count)", str(d)),
                         [(pack("<QQ", MAX, 1), word(0) + word(MAX))], smaller=True)

    def test_unknown_wide_division_and_late_failure(self):
        source = """program balance
checked integers
input x:i128 d:i128
account state signer mut owned q:i128 r:i128
state.q = 77
state.r = x % d
state.q = x / d
accept
"""
        minimum = -(2**127)
        self.compare(source, [(word(minimum) + word(-1), 11),
                              (word(10) + word(0), 11),
                              (word(minimum) + word(1), word(minimum) + word(0)),
                              (word(-7) + word(3), word(-2) + word(-1))], smaller=False)
