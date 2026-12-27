"""Require both proof-driven simplification and observable transaction equality."""
import ast
from struct import iter_unpack, pack
from types import SimpleNamespace
import unittest

from rb import ir, opt
from rb.compiler import Compiler
from rb.language import Program
from rb.native_facts import CheckedU64
from rb.sbpf import elf
from rb.typed_ranges import Facts
from test_compact_families import LiteSVM, execute


SMALL = """program length
checked integers
input mode:u8 count:u64
account state signer mut owned amount:u64
native fn centimeters(n:u64) -> u64 = n * 100 + 1
if mode == 0
    require count <= 10 else 722
else
    require count <= 20 else 723
end
let value:u64 = centimeters(count)
require value <= 2001 else 724
state.amount = value * 100
accept
"""

SHARED = """program inventory
checked integers
input first:u64 second:u64
account stock signer mut owned a:u64 b:u64
native fn pallets(n:u64) -> u64 = n * 16 + 4
native fn packs(p:u64) -> u64 = pallets(p) * 2
require first <= 15 else 810
require second <= 90 else 811
let a:u64 = packs(first)
let b:u64 = packs(second)
require a <= 488 else 812
require b <= 2888 else 813
stock.a = a * 8
stock.b = b * 8
accept
"""


def parse(text):
    return ast.parse(text, mode="eval").body


def build(source, enabled=True):
    c = Compiler(Program(ir.encode(source)), True)
    c.typed_ranges = enabled
    c.compact_math = True
    c.register_alloc = True
    return c, c.build()[0]


class NativeAnalysis(unittest.TestCase):
    def test_result_range_is_not_a_totality_proof(self):
        native = Facts(Program(ir.encode(SHARED))).native
        expr = parse("(x + 1) / 2")
        self.assertEqual(native.infer(expr, {"x": (0, opt.MAX)}),
                         CheckedU64((0, opt.MAX // 2), False))
        self.assertEqual(native.infer(expr, {"x": (0, 15)}), CheckedU64((0, 8), True))
        call = parse("__rbi_leaf_packs(x)")
        self.assertEqual(native.infer(call, {"x": (0, 15)}), CheckedU64((8, 488), True))
        self.assertFalse(native.infer(call, {}).total)

    def test_shared_intervals_are_order_independent(self):
        for scopes in (({}, {"x": (1, 3)}), ({"x": (1, 3)}, {})):
            native = Facts(Program(ir.encode(SHARED))).native
            for scope in scopes:
                native.record("__rbi_leaf_packs", [parse("x")], scope)
            self.assertEqual(native.parameters("__rbi_leaf_packs", ["p"]), {"p": (0, opt.MAX)})

    def test_join_keeps_common_bounds_and_edges_only(self):
        facts = Facts(SimpleNamespace(inputs={x: (i * 8, "u64") for i, x in enumerate("abc")}))
        facts.enter(parse("c < 7"))
        facts.refine(parse("a >= b"))
        facts.refine(parse("a <= 100"))
        facts.refine(parse("c >= b"))
        facts.bind("tmp", parse("a"))
        facts.otherwise()
        facts.refine(parse("a <= 120"))
        facts.refine(parse("b <= a"))
        facts.leave()
        self.assertEqual(facts.ranges["a"], (0, 120))
        self.assertNotIn("tmp", facts.ranges)
        self.assertTrue(facts.proves([], 0, parse("a >= b")))
        self.assertFalse(facts.proves([], 0, parse("c >= b")))
        self.assertFalse(facts.proves([], 0, parse("a <= 100")))

    def test_adaptive_expansion_respects_site_count_and_evaluation(self):
        native = Facts(Program(ir.encode(SHARED))).native
        expr = parse("__rbi_leaf_pallets(x)")
        facts = {"x": (0, 90)}
        self.assertEqual(ast.unparse(native.expand(expr, facts)), "x * 16 + 4")
        native.count(expr)
        self.assertIsNone(native.expand(expr, facts))
        self.assertIsNone(native.expand(parse("__rbi_leaf_pallets(1 / x)"), facts))

    def test_shared_body_requires_status_only_at_the_unbounded_site(self):
        source = SHARED.replace("require second <= 90 else 811\n", "")
        c, image = build(source)
        code = list(iter_unpack("<BBhi", image[len(elf(b"")):]))
        first, second = c.leaves["__rbi_leaf_packs"]
        self.assertEqual(c.native_facts.incoming["__rbi_leaf_packs"], ((0, opt.MAX),))
        self.assertNotEqual(code[first + 1][:2], (0x55, 0))
        self.assertEqual(code[second + 1][:2], (0x55, 0))
        self.assertIn(813, c.failures)
        self.assertNotIn(812, c.failures)

    def test_budget_falls_back_on_repeated_subtrees(self):
        functions = {"__rbi_leaf_f0": (["x"], parse("x"))}
        for n in range(1, 8):
            arg = f"__rbi_leaf_f{n-1}(x)"
            functions[f"__rbi_leaf_f{n}"] = ["x"], parse(f"{arg} + {arg}")
        facts = Facts(SimpleNamespace(inputs={}, body=[], functions=functions))
        self.assertFalse(facts.native.infer(parse("__rbi_leaf_f7(1)"), {}).total)


@unittest.skipIf(LiteSVM is None, "solders required")
class CheckedPrograms(unittest.TestCase):
    def replay(self, source, message, expected):
        _, original = build(source, False)
        c, candidate = build(source)
        before, after = [execute(image, message, bytes(len(expected)))
                         for image in (original, candidate)]
        self.assertEqual(before[0], after[0])
        self.assertEqual(after[0][:2], (None, expected))
        self.assertLess(len(candidate), len(original))
        self.assertLess(after[1], before[1])
        self.assertIsNone(c.native_env)
        self.assertIsNone(c.intervals)
        return c

    def test_join_allows_one_expansion(self):
        c = self.replay(SMALL, pack("<BQ", 1, 20), pack("<Q", 200100))
        self.assertEqual(c.leaves, {})
        self.assertEqual(set(c.failures) & {11, 722, 723, 724}, {722, 723})

    def test_both_callers_and_nested_result(self):
        c = self.replay(SHARED, pack("<QQ", 15, 90), pack("<QQ", 3904, 23104))
        self.assertEqual({name: len(sites) for name, sites in c.leaves.items()},
                         {"__rbi_leaf_packs": 2, "__rbi_leaf_pallets": 1})
        self.assertEqual(c.native_facts.incoming,
                         {"__rbi_leaf_packs": ((0, 90),), "__rbi_leaf_pallets": ((0, 90),)})
        self.assertEqual(set(c.failures) & {11, 810, 811, 812, 813}, {810, 811})
