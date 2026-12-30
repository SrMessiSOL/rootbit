"""Negative controls for private word promotion and copy coalescing."""
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.frame_registers import LD, ST, promote
from rb.sbpf import Assembler, FP
from test_scalar_cleanup import LEDGER, OPTIONS


def body():
    c = Assembler()
    c.sections, c.fixed_store_checks, c.write_sections = [], [], []
    c.verify_all = c.store_bounds = c.outlining = False
    return c


class FrameRegisters(unittest.TestCase):
    def test_requires_explicit_checked_allocation(self):
        blob = ir.encode(LEDGER)
        self.assertEqual(compile_program(blob, **OPTIONS), compile_program(blob, frame_registers=False, **OPTIONS))
        for opts in ({}, dict(register_alloc=True), dict(typed_ranges=True)):
            with self.assertRaisesRegex(ValueError, "frame registers"):
                compile_program(blob, frame_registers=True, **opts)
        with self.assertRaisesRegex(ValueError, "frame registers"):
            compile_program(blob, frame_registers=1, **OPTIONS)
        with self.assertRaisesRegex(ValueError, "frame registers"):
            bundle([(1, LEDGER)], frame_registers=True, outline=True, **OPTIONS)

    def test_split_around_a_guard(self):
        c = body()
        c.store(FP, -8, 2)
        c.emit(0xbc, 2, 2, text="mov32 r2, r2")
        c.check("==", 2, 0, 42)
        c.store(FP, -16, 2)
        c.load(2, FP, -8)
        c.emit(0x77, 2, imm=32, text="r2 >>= 32")
        c.store(FP, -24, 2)
        c.sections = [("line 1 let", 0), ("line 2 let", 4), ("returns", 7)]
        promote(c)
        self.assertLess(len(c.insns), 7)
        self.assertFalse(any(op in (LD, ST) and off == -8 for op, _, _, off, *_ in c.insns))
        self.assertEqual([off for op, _, _, off, *_ in c.insns if op == ST], [-16, -24])
        self.assertIn(c.failures[42], [row[3] for row in c.insns])
        self.assertEqual(c.sections[-1][1], len(c.insns))

    def test_all_reloads_and_overlapping_intervals(self):
        c = body()
        c.store(FP, -8, 2)
        c.store(FP, -16, 3)
        c.load(2, FP, -8)
        c.alu("+", 2, 1)
        c.load(3, FP, -16)
        c.alu("+", 2, 3, reg=True)
        c.load(3, FP, -8)
        c.alu("+", 2, 3, reg=True)
        c.store(FP, -24, 2)
        promote(c)
        self.assertEqual([r[3] for r in c.insns if r[0] in (ST, LD)], [-24])

    def unchanged(self, c):
        before = list(c.insns)
        promote(c)
        self.assertEqual(c.insns, before)

    def test_no_entry_call_alias_or_partial_access(self):
        for barrier in (lambda c: c.mark("incoming"), lambda c: c.load(4, 5),
                        lambda c: c.load(4, FP, -8, 4), lambda c: c.store(FP, -6, 3, 2),
                        lambda c: c.store(4, 0, 3), lambda c: c.emit(0x85, imm=71),
                        lambda c: c.emit(0xff), lambda c: c.branch("==", 2, 1, "join")):
            c = body()
            c.store(FP, -8, 2)
            barrier(c)
            c.load(3, FP, -8)
            c.mark("join")
            self.unchanged(c)

    def test_live_word_outside_region(self):
        for side in ("future", "loop", "call", "indirect", "partial"):
            c = body()
            c.mark("top")
            if side == "loop":
                c.load(4, FP, -8)
            c.store(FP, -8, 2)
            c.load(3, FP, -8)
            c.mark("later")
            if side == "loop":
                c.repeat_bounds[len(c.insns)] = 1
                c.branch("==", 3, 42, "top")
            elif side == "future":
                c.load(4, FP, -8)
            elif side == "call":
                c.emit(0x85, imm=71)
            elif side == "partial":
                c.load(5, FP, -4, 4)
            else:
                c.load(2, 5)
            self.unchanged(c)

    def test_protected_regions_and_pressure(self):
        for flag in ("verify_all", "outlining", "leaves", "fixed_store_checks", "store_bounds",
                     "expired_loop_slots", "protected", "pressure"):
            c = body()
            c.store(FP, -8, 2)
            c.load(3, FP, -8)
            if flag == "protected":
                c.sections = [("protected", 0), ("returns", 2)]
                c.write_sections = [(0, 1)]
            elif flag == "pressure":
                for reg in (0, 4, 5):
                    c.store(FP, -16, reg)
            else:
                setattr(c, flag, True)
            self.unchanged(c)

    def test_must_preserve_live_source_and_destination(self):
        for instruction in ((0xbc, 3, 3, 0, 0), (0x77, 3, 0, 0, 32)):
            c = body()
            c.mov(3, 2)
            c.emit(*instruction)
            c.alu("+", 3, 2, reg=True)
            c.store(FP, -8, 3)
            self.unchanged(c)
        c = body()
        c.mov(3, 2)
        c.alu("+", 3, 1)
        c.store(FP, -8, 2)
        c.store(FP, -16, 3)
        self.unchanged(c)
        c = body()
        c.mov(3, 2)
        c.branch("==", 3, 1, "join")
        c.const(3, 5)
        c.mark("join")
        c.store(FP, -8, 3)
        self.unchanged(c)
