"""Check the actual instruction edits and limits of post-allocation reuse."""
from importlib.util import find_spec
from types import SimpleNamespace
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.operands import reuse
from rb.sbpf import ALU, FP, JUMPS, LOAD
from test_frame_registers import body
from test_scalar_cleanup import LEDGER, OPTIONS


def condition(cond, swapped, literal=23):
    c = body()
    c.const(4, literal)
    d, s = (4, 2) if swapped else (2, 4)
    c.check(cond, d, s, 523, reg=True)
    c.store(1, 72, 2)
    return c


class Operands(unittest.TestCase):
    def test_policy(self):
        opts = dict(OPTIONS, frame_registers=True, source_reuse=True, frame_values=True)
        tagged = LEDGER.replace("input weight", "input tag:u8 weight")
        for build, arg in ((compile_program, ir.encode(LEDGER)), (bundle, [(1, tagged)])):
            for extra in (dict(operand_reuse=True), dict(flow_values=True, operand_reuse=1)):
                with self.assertRaisesRegex(ValueError, "operand reuse"):
                    build(arg, **opts, **extra)
            self.assertEqual(build(arg, **opts, flow_values=True),
                             build(arg, **opts, flow_values=True, operand_reuse=False))

    def test_guard_direction_and_target(self):
        reverse = {"==": "==", "!=": "!=", ">=": "<=", "<=": ">=", "<": ">", ">": "<"}
        for cond, mirrored in reverse.items():
            for swapped in (False, True):
                c = condition(cond, swapped)
                reuse(c)
                op = JUMPS[mirrored if swapped else cond]
                self.assertEqual(c.insns[0][:5], (op, 2, 0, c.failures[523], 23))
                self.assertEqual(len(c.insns), 2)
        for value in (-1, 1 << 31, (1 << 64)-1):
            self.unchanged(condition("<", False, value))

    def test_reuse_across_guard_and_arithmetic(self):
        c = body()
        c.const(3, 7)
        c.check("<", 2, 3, 77, reg=True)
        c.alu("/", 2, 3, reg=True)
        c.store(1, 88, 2)
        reuse(c)
        self.assertEqual([x[:5] for x in c.insns[:2]],
                         [(JUMPS["<"], 2, 0, c.failures[77], 7), (ALU["/"], 2, 0, 0, 7)])
        for symbol in ("/", "%"):
            c = body()
            c.const(3, 0)
            c.alu(symbol, 2, 3, reg=True)
            c.store(1, 88, 2)
            self.unchanged(c)

    def test_recomputed_result_can_feed_guard(self):
        c = body()
        c.mov(3, 2)
        c.alu("+", 3, 4, reg=True)
        c.alu("+", 2, 4, reg=True)
        c.check("==", 2, 0, 77)
        c.store(1, 72, 3)
        reuse(c)
        self.assertEqual(sum(row[0] == ALU["+"] + 8 for row in c.insns), 1)
        self.assertEqual(c.insns[-2][:5], (JUMPS["=="], 3, 0, c.failures[77], 0))

    def test_private_word_survives_read_but_not_aliasing_writes(self):
        for barrier in (None, lambda c: c.store(FP, -7, 4, 1),
                        lambda c: c.store(5, -8, 3), lambda c: c.emit(0x85, imm=1)):
            c = body()
            c.const(4, 123)
            c.store(FP, -8, 4)
            c.load(4, 1, 16)
            if barrier:
                barrier(c)
            c.load(3, FP, -8)
            c.check(">", 2, 3, 61, reg=True)
            c.store(1, 64, 2)
            before = c.insns.copy()
            reuse(c)
            if barrier:
                self.assertEqual(c.insns, before)
            else:
                self.assertEqual(c.insns[-2][:5], (JUMPS[">"], 2, 0, c.failures[61], 123))
                self.assertIn(before[2], c.insns)
                self.assertFalse(any(row[0] == LOAD[8] and row[2] == FP for row in c.insns))

    def unchanged(self, c):
        old = c.insns.copy()
        reuse(c)
        self.assertEqual(c.insns, old)

    def test_reaching_definitions_and_barriers(self):
        for barrier in (lambda c: c.mark("join"), lambda c: c.emit(0x85, imm=42),
                        lambda c: c.load(4, 1, 0), lambda c: c.emit(0xff)):
            c = body()
            c.load(3, 1, 0)
            c.mov(4, 3)
            barrier(c)
            c.check("<", 2, 4, 2, reg=True)
            c.store(1, 88, 2)
            if c.insns[2][0] == LOAD[8]:
                # The copy may be dead but the guard must use the new load.
                reuse(c)
                self.assertEqual(c.insns[-2][2], 4)
                self.assertEqual(sum(row[0] == LOAD[8] for row in c.insns), 2)
            else:
                self.unchanged(c)
        c = body()
        c.mov(4, 3)
        c.load(3, 1, 88)
        c.check(">", 4, 3, 122, reg=True)
        c.store(1, 40, 2)
        self.unchanged(c)

    def test_live_on_side_exit(self):
        c = body()
        c.const(4, 12)
        c.branch("<", 2, 4, "other", reg=True)
        c.store(1, 64, 2)
        c.mark("other")
        c.store(1, 72, 4)
        self.unchanged(c)

        # Force a net saving. r4's original value is live only on the
        # taken edge and the target must relocate past the removed copy.
        c = body()
        c.const(4, 12)
        c.mov(5, 4)
        c.branch("<", 2, 5, "commit", reg=True)
        c.const(4, 0)
        c.mark("commit")
        c.store(1, 72, 4)
        before = c.insns.copy()
        reuse(c)
        self.assertEqual(c.insns[1][:5], (JUMPS["<"], 2, 0, "commit", 12))
        self.assertEqual(c.labels["commit"], 3)
        self.assertEqual(c.insns[:1] + c.insns[2:], [before[0], before[3], before[4]])

    def test_protected_account_slot_and_high_literal(self):
        c = body()
        c.p = SimpleNamespace(accounts={"user": SimpleNamespace(slot=-8)})
        c.store(FP, -8, 3)
        c.load(2, FP, -8)
        c.check(">", 2, 7, 921)
        c.store(1, 96, 2)
        self.unchanged(c)
        c = condition("<", False, 1 << 32)
        c.labels["split"] = 1
        self.unchanged(c)
        c = condition(">", False)
        c.sections = [("begin", 0), ("end", 2)]
        c.write_sections = [(0, 1)]
        self.unchanged(c)
        for flag in ("store_bounds", "expired_loop_slots", "fixed_store_checks", "leaves",
                     "verify_all", "outlining"):
            c = condition("==", True)
            setattr(c, flag, True)
            self.unchanged(c)

    @unittest.skipUnless(find_spec("z3"), "z3 required")
    def test_emitted_guards_and_word_operations(self):
        import z3
        x = z3.BitVec("operand", 64)
        ops = {JUMPS["<"]: z3.ULT, JUMPS[">"]: z3.UGT, JUMPS["<="]: z3.ULE,
               JUMPS[">="]: z3.UGE, JUMPS["=="]: lambda a,b: a == b,
               JUMPS["!="]: lambda a,b: a != b}
        failures = []
        for name in JUMPS:
            for swapped in (False, True):
                c = condition(name, swapped, (1 << 31)-1)
                reuse(c)
                op, d, s, _, imm, _ = c.insns[0]
                self.assertEqual((d, s), (2, 0))
                y = z3.BitVecVal((1 << 31)-1, 64)
                old = ops[JUMPS[name]](y, x) if swapped else ops[JUMPS[name]](x, y)
                failures.append(old != ops[op](x, imm))
        for k in (1, 17, 31, 32, 48, 63):
            for symbol in ("*", "/", "%"):
                if symbol == "%" and k > 32:
                    continue
                c = body()
                c.const(3, 1 << k)
                c.alu(symbol, 2, 3, reg=True)
                c.store(1, 8, 2)
                reuse(c)
                self.assertEqual(len(c.insns), 2)
                op, d, s, off, imm, _ = c.insns[0]
                self.assertEqual((d, off), (2, 0))
                actual = {0x67: x << imm, 0x77: z3.LShR(x, imm),
                          0xbc: z3.ZeroExt(32, z3.Extract(31, 0, x)), ALU["&"]: x & imm}[op]
                expected = {"*": x * (1 << k), "/": z3.UDiv(x, 1 << k),
                            "%": z3.URem(x, 1 << k)}[symbol]
                failures.append(actual != expected)
        solver = z3.Solver()
        solver.add(z3.Or(*failures))
        self.assertEqual(solver.check(), z3.unsat)
        solver.reset()
        solver.add(z3.UGT(x, 23) != z3.ULT(x, 23))
        self.assertEqual(solver.check(), z3.sat)
