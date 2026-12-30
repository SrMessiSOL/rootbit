"""The final word value and every intervening entry must be preserved."""
from importlib.util import find_spec
import unittest

from rb import division
from rb.sbpf import Assembler, FP
from rb.shift_pairs import compact_shifts


def machine():
    c = Assembler()
    c.verify_all = c.outlining = c.store_bounds = False
    c.sections, c.write_sections, c.fixed_store_checks = [], [], []
    return c


def shifts(*steps):
    c = machine()
    for bits in steps:
        division.shift(c, 4, bits)
    return c


class ShiftPairs(unittest.TestCase):
    def unchanged(self, c):
        original = c.insns.copy()
        compact_shifts(c)
        self.assertEqual(c.insns, original)

    def test_low_word_and_division_sequences(self):
        c = shifts(32, -32)
        compact_shifts(c)
        self.assertEqual(c.insns, [(0xbc, 4, 4, 0, 0, "mov32 r4, r4")])
        for mode in ("__rb17quot", "__rb17remlo"):
            c = machine()
            division.word_digits(c, mode, False, "done")
            c.mark("done")
            size = len(c.insns)
            compact_shifts(c)
            self.assertEqual(len(c.insns), size - 2)
            self.assertEqual([row[:5] for row in c.insns if row[0] == 0xbc],
                             [(0xbc, 4, 4, 0, 0)] * 2)
            self.assertEqual(c.labels["done"], len(c.insns))

    def test_split_immediates_and_latch_relocation(self):
        for bits in (32, 56, 60, 62, 63, -32, -56, -60, -62, -63):
            c = machine()
            c.mark("again")
            division.digit_shift(c, 2, bits)
            c.repeat_bounds[len(c.insns)] = 7
            c.branch("!=", 3, 0, "again")
            c.sections = [("line 1 let", 0), ("returns", len(c.insns))]
            branch = c.insns[-1]
            compact_shifts(c)
            self.assertEqual(c.insns[0][:5], (0x67 if bits > 0 else 0x77, 2, 0, 0, abs(bits)))
            self.assertEqual(c.insns[1:], [branch])
            self.assertEqual((c.labels, c.repeat_bounds, c.sections[-1]),
                             ({"again": 0}, {1: 7}, ("returns", 2)))

    def test_reject_alternate_entries_and_protected_code(self):
        c = shifts(32, -32)
        c.labels["second"] = 1
        self.unchanged(c)
        c = shifts(32, -32)
        c.sections = [("line 1 let", 0), ("line 2 let", 1)]
        self.unchanged(c)
        for i in (0, 1):
            c = shifts(32, -32)
            c.repeat_bounds[i] = 4
            self.unchanged(c)
            c = shifts(32, -32)
            c.sections = [("protected", i), ("after", i+1)]
            c.write_sections = [(0, 1)]
            self.unchanged(c)
        for flag in ("verify_all", "outlining", "leaves", "fixed_store_checks",
                     "store_bounds", "expired_loop_slots"):
            c = shifts(32, -32)
            setattr(c, flag, True)
            self.unchanged(c)
        c = shifts(32, -32)
        c.jump("unresolved")
        self.unchanged(c)

    def test_only_exact_unsigned_immediates(self):
        for pair in ((-32, 32), (31, -31), (32, -31), (32, 32), (-63, -1), (64, 1)):
            self.unchanged(shifts(*pair))
        for n in (0, -2, 1, 3, 1 << 31):
            for op, first in (("*", 1), ("/", -1)):
                c = shifts(first)
                c.alu(op, 4, n)
                self.unchanged(c)
        for args in ((0x67, 3, 0, 0, 2), (0x67, 4, 1, 0, 2), (0x67, 4, 0, 1, 2),
                     (0x67, 4, 0, 0, 0), (0x6f, 4, 2, 0, 0), (0x2f, 4, 2, 0, 0)):
            c = shifts(1)
            c.emit(*args)
            self.unchanged(c)
        c = machine()
        division.shift(c, FP, 32)
        division.shift(c, FP, -32)
        self.unchanged(c)
        c = shifts(32)
        c.check("==", 4, 0, 13)
        division.shift(c, 4, -32)
        self.unchanged(c)

    @unittest.skipUnless(find_spec("z3"), "z3 required")
    def test_symbolic_word_equivalence(self):
        import z3

        x = z3.BitVec("x", 64)

        def evaluate(rows):
            value = x
            for op, d, s, off, imm, _ in rows:
                self.assertEqual((d, s, off), (4, 4 if op == 0xbc else 0, 0))
                if op == 0x27:
                    value *= imm
                elif op == 0x37:
                    value = z3.UDiv(value, imm)
                elif op == 0x67:
                    value = value << imm
                elif op == 0x77:
                    value = z3.LShR(value, imm)
                elif op == 0xbc:
                    value = z3.ZeroExt(32, z3.Extract(31, 0, value))
                else:
                    self.fail(f"unexpected opcode {op}")
            return value

        cases = [shifts(32, -32)]
        for sign in (1, -1):
            for width in range(31, 64):
                c = machine()
                division.digit_shift(c, 4, sign * width)
                cases.append(c)
            c = shifts(sign * 32)
            c.alu("*" if sign > 0 else "/", 4, 1 << 30)
            cases.append(c)
        differences = []
        for c in cases:
            before = evaluate(c.insns)
            compact_shifts(c)
            self.assertEqual(len(c.insns), 1)
            differences.append(before != evaluate(c.insns))
        solver = z3.Solver()
        solver.add(z3.Or(*differences))
        self.assertEqual(solver.check(), z3.unsat)
        solver.reset()
        solver.add(evaluate(shifts(-32, 32).insns) != evaluate(cases[0].insns))
        self.assertEqual(solver.check(), z3.sat)
