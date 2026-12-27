"""Independent checks for word order, pair projection and proof scope."""
import ast
from importlib.util import find_spec
from struct import pack
from types import SimpleNamespace
import unittest

from rb import ir, opt
from rb.compiler import compile_program
from rb.typed_ranges import Facts, WORD
from test_compact_families import LiteSVM, execute


def expr(text):
    return ast.parse(text, mode="eval").body


def facts(*names):
    return Facts(SimpleNamespace(inputs={name: (i*8, "u64") for i, name in enumerate(names)}))


class Relations(unittest.TestCase):
    def test_partial_order_is_scoped(self):
        f = facts("a", "b", "c")
        f.refine(expr("b <= a"))
        self.assertTrue(f.safe(expr("a - b")))
        self.assertFalse(f.safe(expr("b - a")))
        f.enter(expr("b >= c"))
        self.assertTrue(f.safe(expr("a - c")))
        self.assertFalse(f.safe(expr("c - a")))
        f.otherwise()
        self.assertFalse(f.safe(expr("a - c")))
        self.assertTrue(f.safe(expr("c - b")))
        f.leave()
        self.assertFalse(f.safe(expr("c - b")))
        self.assertFalse(f.safe(expr("a - c")))
        f.enter()
        f.refine(expr("c == b"))
        self.assertTrue(f.safe(expr("a - c")))
        f.leave()
        self.assertFalse(f.safe(expr("a - c")))
        self.assertFalse(f.safe(expr("a - state.free")))

    def test_long_paths_and_cycles_fall_back(self):
        f = facts(*(f"x{i}" for i in range(66)))
        for i in range(65):
            f.refine(expr(f"x{i} >= x{i+1}"))
        self.assertTrue(f.safe(expr("x0 - x64")))
        self.assertFalse(f.safe(expr("x0 - x65")))
        f.refine(expr("x52 >= x51"))
        self.assertFalse(f.safe(expr("x51 - x0")))

    def test_pair_projection_is_monotone(self):
        f = facts("lo", "hi")
        f.ranges.update(lo=(10, 20), hi=(0, 1))
        f.refine_pair((expr("lo"), ast.Constant(opt.MAX)), (expr("hi"), ast.Constant(0)), ast.LtE)
        self.assertEqual(f.ranges["lo"], (10, 20))
        self.assertEqual(f.ranges["hi"], (0, 0))

    @unittest.skipUnless(find_spec("z3"), "z3 required")
    def test_projection_preserves_every_solution(self):
        import z3
        names = ("lo", "hi", "x", "y")
        values = dict(zip(names, z3.Ints("lo hi x y")))
        base = 2**64
        a = values["hi"]*base + values["lo"]
        b = values["y"]*base + values["x"]
        for left, right in ((WORD, WORD), ((0, 1), (0, 0)), ((1, 1), (1, 1)),
                            ((1, 1), (0, 1)), ((0, 0), (0, 0))):
            for op, cond in ((ast.Lt, a < b), (ast.LtE, a <= b), (ast.Eq, a == b),
                             (ast.NotEq, a != b), (ast.Gt, a > b), (ast.GtE, a >= b)):
                f = facts(*names)
                f.ranges.update(hi=left, y=right, x=(1, 17))
                def bounds():
                    return z3.And(*(z3.And(f.ranges[k][0] <= v, v <= f.ranges[k][1])
                                    for k, v in values.items()))
                solver = z3.Solver()
                solver.add(bounds(), cond)
                f.refine_pair((expr("lo"), expr("x")), (expr("hi"), expr("y")), op)
                claims = [bounds()]
                for l, r in (("lo", "x"), ("x", "lo")):
                    if f.safe(expr(f"{l} - {r}")):
                        claims.append(values[l] >= values[r])
                solver.add(z3.Not(z3.And(*claims)))
                self.assertEqual(solver.check(), z3.unsat, (left, right, op))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_transitive_subtraction_keeps_first_failure_and_rollback(self):
        src = """program reserve
checked integers
input available:u64 held:u64 amount:u64
account state signer mut owned remaining:u64
state.remaining = held
require available >= held else 7110
require amount <= held else 7111
state.remaining = available - amount
accept
"""
        images = [compile_program(ir.encode(src), compact_math=True, register_alloc=True,
                                  typed_ranges=enabled)[0] for enabled in (False, True)]
        self.assertLess(len(images[1]), len(images[0]))
        initial = pack("<Q", 93)
        for a, b, c, error in ((10, 5, 2, None), (opt.MAX, 9, 0, None), (0, 0, 0, None),
                               (2, 4, 6, 7110), (3, 3, 4, 7111)):
            (old, cu), (new, after) = [execute(img, pack("<QQQ", a, b, c), initial) for img in images]
            self.assertEqual(old, new)
            if error is None:
                self.assertEqual(new[:2], (None, pack("<Q", a-c)))
                self.assertLess(after, cu)
            else:
                self.assertIn(f"Custom({error})", new[0])
                self.assertEqual(new[1], initial)
                self.assertLessEqual(after, cu)
