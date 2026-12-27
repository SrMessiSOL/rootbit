"""Checked powers with application errors, per-step floors and final overflow."""
from random import Random
from struct import pack
import unittest
from unittest.mock import patch

from rb import ir
from rb.language import Program
from rb.compiler import Compiler
from scale.collections.powers import GRID, measure, power
from test_compact_families import execute, LiteSVM


def credits(scale, guard=True, update="", seed="x"):
    # A prepaid balance loses a fixed fraction per period. Deliberately
    # write before validation and reject one transaction after the result.
    return f"""program credits
checked integers
fn discount(a:u64,b:u64,d:u64) -> u64 = u64(u128(a)*u128(b)/u128(d))
input x:u64 duration:u64 flag:u64
account credits_state signer mut owned old:u64 remaining:u64
credits_state.old = x
require duration <= 65535 else 631
{f'require x <= {scale} else 632' if guard else ''}
var amount:u64 = {scale}
var base:u64 = {seed}
var bits:u64 = duration
for step in 0..16
    if bits == 0
        break
    end
    if bits % 2 == 1
        amount = discount(amount, base, {scale})
    end
    base = discount(base, base, {scale})
    {update}
    bits = bits / 2
done
credits_state.remaining = amount
require flag != 7 else 633
accept
"""


def build(text, compact=True, ranges=True):
    c = Compiler(Program(ir.encode(text)))
    c.typed_ranges, c.compact_math, c.register_alloc = ranges, compact, True
    image = c.build()[0]
    return image, c.scaled_sites


class FixedPowers(unittest.TestCase):
    def test_closure_is_required_on_every_path(self):
        s = 10**18
        self.assertEqual(len(build(credits(s))[1]), 2)
        self.assertFalse(build(credits(s, False))[1])
        self.assertFalse(build(credits(s), compact=False)[1])
        self.assertFalse(build(credits(s), ranges=False)[1])
        self.assertFalse(build(credits(s-1))[1])
        self.assertFalse(build(credits(s, update="if flag == 2\n        base = flag\n    end"))[1])
        self.assertEqual(len(build(credits(s, update="amount = flag"))[1]), 1)
        self.assertFalse(build(credits(s).replace("var bits", "base = flag\nvar bits"))[1])
        self.assertFalse(build(credits(s, update="base = base + 1"))[1])

    def test_subtract_only_after_success(self):
        text = credits(10**18, False, seed="(10000 - x) * 100000000000000")
        self.assertEqual(len(build(text)[1]), 2)
        self.assertFalse(build(text.replace("10000 - x", "10001 - x"))[1])


@unittest.skipUnless(LiteSVM, "requires LiteSVM")
class SignedPowers(unittest.TestCase):
    def paired(self, text, cases, scale, seed=lambda x: x, guarded=True):
        new, sites = build(text)
        with patch("rb.scaled_products.sites", return_value={}):
            old, _ = build(text)
        initial = pack("<QQ", 73, 92)
        if sites:
            self.assertLess(len(new), len(old))
        else:
            self.assertEqual(new, old)
        for x, n, flag in cases:
            with self.subTest(scale=scale, x=x, n=n, flag=flag):
                msg = pack("<QQQ", x, n, flag)
                (err, data, fee, tx), cu = execute(new, msg, initial)
                before, prior = execute(old, msg, initial)
                self.assertEqual((err, data, fee, tx), before)
                self.assertLessEqual(cu, prior)
                code = None
                if n > 65535:
                    code = 631
                elif guarded and x > scale:
                    code = 632
                elif seed(x) < 0:
                    code = 11
                else:
                    try:
                        result = power(seed(x), n, scale)
                    except OverflowError:
                        code = 11
                    else:
                        if flag == 7:
                            code = 633
                if code:
                    self.assertIn(f"Custom({code})", str(err))
                    self.assertEqual(data, initial)
                else:
                    self.assertIsNone(err)
                    self.assertEqual(data, pack("<QQ", x, result))

    def test_integer_oracle_multiple_scales(self):
        rng = Random(492)
        for scale in (1, 10000, 2**31-1, 10**12, 10**18, (2**31-1)**2):
            cases = [(0, 0, 0), (0, 1, 0), (scale, 65535, 0), (scale-1, 65535, 0),
                     (scale+1, 65536, 0), (scale+1, 1, 7), (scale//2, 11, 7)]
            cases += [(rng.randrange(scale+1), rng.choice((2, 3, 5, 9, 63, 256, 32768)), 0)
                      for _ in range(12)]
            self.paired(credits(scale), cases, scale)

    def test_checked_subtraction_and_unbounded_last_square(self):
        s = 10**18
        self.paired(credits(s, False, seed="(10000 - x) * 100000000000000"),
                    [(x, n, 7 if x > 10000 else 0) for x in (0, 3, 10000, 10001, 2**64-1)
                     for n in (0, 3, 65536)], s, lambda x: (10000-x)*10**14, False)
        self.paired(credits(s, False), [(2**64-1, n, 0) for n in (0, 1, 2)]
                    + [(s+7, 3, 0), (s*5, 1, 7)], s, guarded=False)

    def test_joint_growth(self):
        small, large, combined = measure((GRID[0], GRID[1], GRID[-1]))
        self.assertEqual(small["bytes"], large["bytes"])
        self.assertEqual(small["optimized"], large["optimized"])
        self.assertGreater(combined["bytes"], large["bytes"])
