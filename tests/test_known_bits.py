"""Positive and negative controls for post-allocation scalar facts."""
from importlib.util import find_spec
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.known_bits import MASK, UNKNOWN, _alu, _join, simplify
from rb.sbpf import ALU, FP
from test_frame_registers import body
from test_scalar_cleanup import LEDGER, OPTIONS


def low(c, d=2):
    c.emit(0xbc, d, d, text=f"mov32 r{d}, r{d}")


class KnownBits(unittest.TestCase):
    def test_policy(self):
        opts = dict(OPTIONS, frame_registers=True, source_reuse=True)
        tagged = LEDGER.replace("input weight", "input tag:u8 weight")
        for build, arg in ((compile_program, ir.encode(LEDGER)), (bundle, [(1, tagged)])):
            for option in ("shift_pairs", "flow_values"):
                with self.assertRaisesRegex(ValueError, "require frame values"):
                    build(arg, **opts, **{option: True})
                with self.assertRaisesRegex(ValueError, "require frame values"):
                    build(arg, **opts, frame_values=True, **{option: 1})
            previous = build(arg, **opts, frame_values=True)
            self.assertEqual(previous, build(arg, **opts, frame_values=True,
                                             shift_pairs=False, flow_values=False))

    def test_all_predecessors_must_fit(self):
        for width in (1, 2, 4, 8):
            c = body()
            c.load(2, 1, 24, width)
            c.branch("==", 4, 0, "join")
            c.load(2, 1, 12, 4)
            c.mark("join")
            c.load(3, 1, 32)
            low(c)
            c.store(1, 64, 2)
            old = c.insns.copy()
            simplify(c)
            self.assertEqual(c.insns, old if width == 8 else old[:4] + old[5:])
            self.assertEqual(c.labels["join"], 3)

    def test_exact_rhs_and_join(self):
        for alternate in (7, 8):
            c = body()
            c.const(3, 7)
            c.branch("!=", 5, 0, "both")
            c.const(3, alternate)
            c.mark("both")
            c.load(2, 1, 32)
            c.alu("+", 2, 3, reg=True)
            c.store(1, 32, 2)
            old = c.insns.copy()
            simplify(c)
            if alternate == 7:
                self.assertEqual(c.insns[-2][:5], (ALU["+"], 2, 0, 0, 7))
                self.assertFalse(any(row[0] == 0xb7 for row in c.insns))
                self.assertEqual(c.labels["both"], 1)
            else:
                self.assertEqual(old, c.insns)

    def test_guard_fallthrough(self):
        for cond in ("==", "!=", "<"):
            c = body()
            c.check(cond, 4, 0, 57)
            c.alu("|", 2, 4, reg=True)
            c.store(1, 32, 2)
            guard = c.insns[0]
            simplify(c)
            self.assertEqual(len(c.insns), 2 if cond == "!=" else 3)
            self.assertIs(c.insns[0], guard)

    def test_reload_partial_writes_and_barriers(self):
        for barrier in (None, lambda c: c.store(FP, -7, 3, 1), lambda c: c.store(4, 0, 2),
                        lambda c: c.emit(0x85, imm=3), lambda c: c.emit(0xff)):
            c = body()
            c.load(2, 1, 0, 1)
            c.store(FP, -8, 2)
            if barrier:
                barrier(c)
            c.load(3, FP, -8)
            low(c, 3)
            c.store(1, 128, 3)
            before = c.insns.copy()
            simplify(c)
            self.assertEqual(c.insns, before if barrier else before[:3] + before[4:])

    def test_protected_loop_and_inconclusive(self):
        c = body()
        c.load(2, 1, 24, 1)
        c.mark("loop")
        c.const(4, 9)
        low(c)
        c.store(1, 32, 2)
        c.load(2, 1, 48)
        c.repeat_bounds[5] = 2
        c.branch("==", 2, 4, "loop", reg=True)
        before = c.insns.copy()
        simplify(c)
        self.assertEqual(c.insns, before)
        for barrier in ("section", "split", "missing"):
            c = body()
            c.const(2, MASK)
            c.store(1, 32, 2)
            if barrier == "section":
                c.sections = [("write", 0), ("done", 2)]
                c.write_sections = [(0, 1)]
            elif barrier == "split":
                c.mark("end")
                c.labels["high"] = 1
            else:
                c.jump("nowhere")
            before = c.insns.copy()
            simplify(c)
            self.assertEqual(c.insns, before)

    def test_positive_negative_and_unrepresentable_constants(self):
        for n in (MASK, MASK - (1 << 31) + 1, MASK - (1 << 31), 1 << 31, 1 << 32):
            c = body()
            c.const(2, n)
            c.store(1, 32, 2)
            simplify(c)
            if n >= (1 << 64) - (1 << 31):
                self.assertEqual(c.insns[0][:5], (0xb7, 2, 0, 0, n - (1 << 64)))
                self.assertEqual(len(c.insns), 2)
            else:
                self.assertEqual(len(c.insns), 3)

    def test_uncertain_divisor_preserves_trap(self):
        for op in ("/", "%"):
            for known_zero in (False, True):
                c = body()
                c.const(2, 0)
                if known_zero:
                    c.const(3, 0)
                c.alu(op, 2, 3, reg=True)
                before = c.insns.copy()
                simplify(c)
                self.assertEqual(c.insns, before)

    def test_join_requires_evidence_on_both_edges(self):
        self.assertEqual(_join({2: (7, 7), 3: (4, 4)}, {2: (5, 5)}), {2: (5, 7)})
        self.assertEqual(_join({3: (0, 0)}, {3: (MASK, MASK)}), {})

    @unittest.skipUnless(find_spec("z3"), "z3 required")
    def test_bitwise_facts_and_identities(self):
        import z3
        x, y, lo, hi, a, b = z3.BitVecs("x y lo hi a b", 64)
        def fits(value, must, may):
            return z3.And(value & must == must, value & may == value)
        solver = z3.Solver()
        solver.add(fits(x, lo, hi), fits(y, a, b))
        # Check transfer functions on arbitrary symbolic incoming masks.
        formulas = [(x & y, lo & a, hi & b), (x | y, lo | a, hi | b),
                    (x ^ y, (lo & ~b) | (a & ~hi), (hi & ~a) | (b & ~lo))]
        solver.add(z3.Or(*[z3.Not(fits(*item)) for item in formulas],
                         z3.And(hi & ~a == 0, x & y != x),
                         z3.And(b & ~lo == 0, x | y != x),
                         z3.And(z3.ULT(hi, a), z3.UGE(x, y))))
        self.assertEqual(solver.check(), z3.unsat)
        for base in ALU.values():
            self.assertFalse(_alu(base, UNKNOWN, UNKNOWN)[1])
