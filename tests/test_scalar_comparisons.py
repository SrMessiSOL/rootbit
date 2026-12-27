"""Check order-flag specialization across statement and ABI boundaries."""
import ast
import operator
from struct import pack
import unittest

from rb import ir, opt
from rb.checked_wide import specialize
from rb.compiler import compile_program
from rb.language import Program
from rb.registers import reuse_predicates
from test_compact_families import LiteSVM, execute
from test_registers import assembler


WAREHOUSE = """program warehouse
checked integers
input stock:u64 demand:u64
account record signer mut owned left:u64
record.left = 3
require demand <= stock else 901
require demand > 0 else 902
record.left = stock - demand
accept
"""
METER = """program meter
checked integers
input value:u64 threshold:u64
account state signer mut owned result:u64
if value {op} threshold
    state.result = 21
else
    state.result = 29
end
accept
"""


def images(source):
    blob = ir.encode(source)
    return [compile_program(blob, compact_math=True, register_alloc=True, typed_ranges=enabled)[0]
            for enabled in (False, True)]


class ScalarComparisons(unittest.TestCase):
    def test_merge_must_agree_on_all_edges(self):
        for effect in ("same", "other", "store", "call", "width", "barrier", "changed"):
            c = assembler()
            c.load(2, 0)
            c.branch("==", 2, 1, "join")
            c.load(2, 0)
            if effect == "other":
                c.load(2, 0, 8)
            elif effect == "store":
                c.store(6, 8, 2)
            elif effect == "call":
                c.emit(0x85)
            elif effect == "width":
                c.load(2, 0, 0, 1)
            elif effect == "changed":
                c.alu("+", 0, 8)
            elif effect == "barrier":
                c.sections = [("protected", 3), ("end", 4)]
                c.write_sections = [(0, 1)]
            c.mark("join")
            c.load(2, 0)
            c.check("==", 2, 2, 33)
            original = c.insns.copy()
            reuse_predicates(c)
            expected = original[:2] + original[3:]
            if effect == "same":
                expected = expected[:2] + expected[3:]
            self.assertEqual(c.insns, expected, effect)

    def test_no_fallthrough_and_loop_entry(self):
        c = assembler()
        c.load(2, 0)
        c.branch("!=", 2, 1, "second")
        c.const(2, 0)
        c.store(6, 8, 2)
        c.const(2, 0)
        c.store(6, 16, 2)
        c.jump("done")
        c.mark("second")
        c.load(2, 0)
        c.check("<", 2, 9, 34)
        c.mark("retry")
        c.load(2, 0)
        c.repeat_bounds[len(c.insns)] = 3
        c.branch("==", 2, 10, "retry")
        c.mark("done")
        original = c.insns.copy()
        reuse_predicates(c)
        self.assertEqual(c.insns, original[:4] + original[5:7] + original[8:])
        self.assertEqual(c.repeat_bounds, {8: 3})
        self.assertEqual(c.labels, {"second": 6, "retry": 7, "done": 9})

    def test_structure_and_observable_flag(self):
        p = Program(ir.encode(METER.format(op="==")))
        original = p.body
        flag = next(row[1] for _, row in p.body if row[0] == "var")
        i = next(i for i, (_, row) in enumerate(original) if row[0] == "var")
        body, skipped = specialize(p, set())
        self.assertEqual(skipped, set(range(i, i + 8)))
        self.assertEqual([line for line, _ in body], [line for line, _ in original])
        self.assertEqual(ast.unparse(body[i + 8][1][1]), "value == threshold")
        for line, _ in original[i:i + 9]:
            self.assertEqual(specialize(p, {line}), (original, set()))
        for before, edit in ((False, ["let", "seen", "=", ast.Name(flag)]),
                             (False, [flag, "=", ast.Constant(1)]),
                             (True, ["var", flag, "=", ast.Constant(0)])):
            p.body = original.copy()
            p.body.insert(0 if before else -1, (99, edit))
            self.assertEqual(specialize(p, set()), (p.body, set()))
        p.body = original
        p.body[i + 5][1][2] = ast.Constant(1)
        self.assertEqual(specialize(p, set()), (p.body, set()))
        p.body[i + 5][1][2] = ast.Constant(2)
        p.body[i + 4][1][1].ops[0] = ast.LtE()
        self.assertEqual(specialize(p, set()), (p.body, set()))

    def test_operand_stability(self):
        for arg in ("state.result", "clock_slot()", "threshold + 1", None):
            p = Program(ir.encode(METER.format(op="<")))
            i = next(i for i, (_, row) in enumerate(p.body) if row[0] == "var")
            for j in (1, 4):
                p.body[i + j][1][1].left = ast.parse(arg or p.body[i][1][1], mode="eval").body
            self.assertEqual(specialize(p, set()), (p.body, set()), arg)
        for kind in ("i64", "u128", "i128"):
            p = Program(ir.encode(METER.format(op="<").replace("u64", kind)))
            self.assertFalse(specialize(p, set())[1])

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_all_edges_and_thresholds(self):
        for op, relation in (("<", operator.lt), ("<=", operator.le), ("==", operator.eq),
                             ("!=", operator.ne), (">", operator.gt), (">=", operator.ge)):
            builds = images(METER.format(op=op))
            self.assertLess(len(builds[1]), len(builds[0]))
            for value, limit in ((0, 0), (0, opt.MAX), (opt.MAX, 0), (opt.MAX, opt.MAX),
                                 (1 << 63, (1 << 63) - 1)):
                results = [execute(elf, pack("<QQ", value, limit), bytes(8)) for elf in builds]
                (before, cu), (after, cost) = results
                self.assertEqual(before, after)
                self.assertLess(cost, cu)
                self.assertEqual(after[:2], (None, pack("<Q", 21 if relation(value, limit) else 29)))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_word_literals_keep_both_halves(self):
        for limit in (1 << 31, (1 << 32) - 1, (1 << 63) + 42, opt.MAX):
            source = METER.format(op="<").replace("value < threshold", f"value < {limit}")
            builds = images(source)
            for value in (limit - 1, limit):
                (old, _), (new, _) = [execute(elf, pack("<QQ", value, 7), bytes(8))
                                        for elf in builds]
                self.assertEqual(old, new)
                self.assertEqual(new[:2], (None, pack("<Q", 21 if value < limit else 29)))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_guarded_subtraction_and_rollback(self):
        builds = images(WAREHOUSE)
        initial = pack("<Q", 13)
        for stock, demand, error in ((0, 1, 901), (0, 0, 902), (11, 0, 902),
                                     (opt.MAX, 1, None), (opt.MAX, opt.MAX, None)):
            (before, cu), (after, cost) = [execute(elf, pack("<QQ", stock, demand), initial)
                                           for elf in builds]
            self.assertEqual(before, after)
            self.assertLess(cost, cu)
            if error:
                self.assertIn(f"Custom({error})", after[0])
                self.assertEqual(after[1], initial)
            else:
                self.assertEqual(after[:2], (None, pack("<Q", stock - demand)))
