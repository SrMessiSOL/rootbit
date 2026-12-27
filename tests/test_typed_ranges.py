"""Cross-check successful range refinements with integer constraints."""
import ast
from importlib.util import find_spec
from types import SimpleNamespace
import unittest

from rb import ir, opt
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.language import Program
from rb.typed_ranges import Facts, ordered_guard
from test_compact_families import LiteSVM, execute, word


SOURCE = """program quote
checked integers
input x:u64
account state signer mut owned result:u64
require x <= 1000 else 7001
let cost:u64 = x * 10
require cost <= 10000 else 7002
state.result = cost
accept
"""


def parse(text):
    return ast.parse(text, mode="eval").body


class RangeProof(unittest.TestCase):
    def test_strict_policy_flag_and_compatibility(self):
        blob = ir.encode(SOURCE)
        for x in (1, "false", None):
            with self.assertRaisesRegex(ValueError, "range policy"):
                compile_program(blob, typed_ranges=x)
            with self.assertRaisesRegex(ValueError, "range policy"):
                bundle([(1, SOURCE)], typed_ranges=x)
        self.assertEqual(compile_program(blob), compile_program(blob, typed_ranges=False))
        self.assertEqual(compile_program(blob, False), compile_program(blob, False, typed_ranges=True))

    def test_exact_template_only(self):
        body = Program(ir.encode(SOURCE)).body
        end = next(i for i, (_, r) in enumerate(body) if r[0] == "require")
        test = body[end][1][1]
        full = ordered_guard(body, end, test)
        self.assertEqual(ast.unparse(full), "x <= 1000")
        for offset in (3, 6):
            changed = list(body)
            line, words = changed[end - offset]
            changed[end - offset] = line, [*words[:-1], ast.Constant(1)]
            self.assertIsNone(ordered_guard(changed, end, test))
        self.assertIsNone(ordered_guard(body, end - 1, test))

    def test_divisor_and_intermediate_have_separate_obligations(self):
        facts = Facts(SimpleNamespace(inputs={"x": (0, "u64"), "y": (8, "u8")}))
        facts.refine(parse("x != 0"))
        self.assertEqual(opt.bounds(parse("y / x"), facts.ranges), (0, 255))
        self.assertIsNone(opt.bounds(parse("(x + 1) / x"), facts.ranges))
        self.assertIsNone(opt.bounds(parse("x / y"), facts.ranges))
        self.assertIsNone(facts.pure_key(parse("state.value * 0")))
        facts.enter(parse("1000 >= x"))
        self.assertTrue(opt.prove(parse("x * y <= 255000"), facts.ranges))
        facts.otherwise()
        self.assertEqual(facts.ranges["x"], (1001, opt.MAX))
        facts.leave()
        self.assertEqual(facts.ranges["x"], (1, opt.MAX))

    @unittest.skipUnless(find_spec("z3"), "z3 required")
    def test_no_excluded_word_on_either_edge(self):
        import z3
        x = z3.Int("value")
        for k in (0, 1, 255, 2**31, opt.MAX - 1, opt.MAX):
            for op, cond in (("<", x < k), ("<=", x <= k), ("==", x == k), ("!=", x != k),
                             (">=", x >= k), (">", x > k)):
                facts = Facts(SimpleNamespace(inputs={"x": (0, "u64")}))
                facts.enter(parse(f"x {op} {k}"))
                for taken in (True, False):
                    if not taken:
                        facts.otherwise()
                    lo, hi = facts.ranges["x"]
                    solver = z3.Solver()
                    solver.add(x >= 0, x <= opt.MAX, cond if taken else z3.Not(cond),
                               z3.Or(x < lo, x > hi))
                    self.assertEqual(solver.check(), z3.unsat, (op, k, taken))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_successor_only_and_exact_first_error(self):
        baseline, candidate = [compile_program(ir.encode(SOURCE), compact_math=True, register_alloc=True,
                                               typed_ranges=t)[0] for t in (False, True)]
        self.assertLess(len(candidate), len(baseline))
        for x in (0, 1, 999, 1000, 1001, opt.MAX // 10 + 1, opt.MAX):
            before, after = [execute(image, word(x, 64), word(7, 64)) for image in (baseline, candidate)]
            self.assertEqual(before[0], after[0])
            self.assertLessEqual(after[1], before[1])
            if x <= 1000:
                self.assertEqual(after[0][:2], (None, word(10*x, 64)))
            else:
                self.assertIn("Custom(7001)", after[0][0])
                self.assertEqual(after[0][1], word(7, 64))
