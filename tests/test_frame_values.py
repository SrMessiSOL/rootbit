"""Opt-in private transfers across indirect reads and dead spill chains."""
from types import SimpleNamespace
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.frame_registers import LD, ST, promote
from rb.sbpf import FP
from test_frame_registers import body
from test_scalar_cleanup import LEDGER, OPTIONS


def machine(enabled=True):
    c = body()
    c.source_reuse = True
    c.frame_values = enabled
    return c


def transfers(c):
    return [row[:4] for row in c.insns if row[0] == ST and row[1] == FP
            or row[0] == LD and row[2] == FP]


class FrameValues(unittest.TestCase):
    def test_explicit_policy(self):
        opts = dict(OPTIONS, frame_registers=True)
        tagged = LEDGER.replace("input weight", "input tag:u8 weight")
        for build, arg in ((compile_program, ir.encode(LEDGER)), (bundle, [(1, tagged)])):
            for extra in (dict(frame_values=True), dict(source_reuse=True, frame_values=1)):
                with self.assertRaisesRegex(ValueError, "frame values"):
                    build(arg, **opts, **extra)
            self.assertEqual(build(arg, **opts, source_reuse=True),
                             build(arg, **opts, source_reuse=True, frame_values=False))

    def test_only_marked_reads_allow_moving_the_spill(self):
        for enabled, marked in ((False, True), (True, False), (True, True)):
            c = machine(enabled)
            c.store(FP, -8, 2)
            c.load(2, 5, -8)
            read = c.insns[-1]
            # Same opcode, offset and destination as the reload. A clone
            # must not inherit the original's non-frame evidence.
            c.input_loads = {id(read): read}
            if not marked:
                c.insns[-1] = tuple(list(read))
            actual = c.insns[-1]
            c.check("==", 2, 0, 823)
            c.load(3, FP, -8)
            c.store(1, 64, 3)
            promote(c)
            self.assertEqual(len(transfers(c)), 0 if enabled and marked else 2)
            self.assertTrue(any(row is actual for row in c.insns))
            self.assertEqual(sum(row[3] == c.failures[823] for row in c.insns), 1)

    def test_unknown_read_can_observe_but_not_change_a_word(self):
        for width in (1, 2, 4, 8):
            c = machine()
            c.store(FP, -16, 2)
            c.load(3, 4, -16, width)
            c.load(2, FP, -16)
            c.store(1, 64, 2)
            before = c.insns.copy()
            promote(c)
            self.assertEqual(c.insns, before[:2] + before[3:])

    def test_surviving_register_precedes_new_interval(self):
        # An attempted early promotion turns these two removable transfers
        # into copies on opposite sides of a non-renamable input read.
        c = machine()
        c.store(FP, -8, 2)
        c.load(3, 1, 48)
        read = c.insns[-1]
        c.input_loads = {id(read): read}
        c.load(2, FP, -8)
        c.store(1, 64, 2)
        write = c.insns[-1]
        promote(c)
        self.assertEqual(c.insns, [read, write])

    def test_no_value_leaks_across_writes_joins_or_clobbers(self):
        for barrier in (lambda c: c.mark("join"), lambda c: c.store(4, 0, 3),
                        lambda c: c.store(FP, -8, 3, 1), lambda c: c.emit(0x85, imm=77),
                        lambda c: c.emit(0xff), lambda c: c.load(2, 5, 8)):
            c = machine()
            c.store(FP, -8, 2)
            c.load(3, 4, 8)
            barrier(c)
            c.load(2, FP, -8)
            c.store(1, 64, 2)
            before = c.insns.copy()
            promote(c)
            self.assertEqual(c.insns, before)

    def test_only_dead_private_transfers_disappear(self):
        c = machine()
        c.store(FP, -8, 2)
        c.load(2, 1, 64)
        c.store(FP, -8, 2)
        c.load(4, FP, -8, 2)
        c.store(1, 72, 4)
        c.input_loads = {id(c.insns[1]): c.insns[1]}
        c.sections = [("start", 0), ("overwrite", 2), ("return", 5)]
        before = c.insns.copy()
        promote(c)
        self.assertEqual(c.insns, before[1:])
        self.assertEqual(c.sections, [("start", 0), ("overwrite", 1), ("return", 4)])

    def test_backedge_and_protected_words_survive(self):
        c = machine()
        c.mark("again")
        c.load(4, FP, -8)
        c.store(1, 64, 4)
        c.store(FP, -8, 2)
        c.store(FP, -16, 2)
        c.store(FP, -24, 2)
        c.p = SimpleNamespace(accounts={"a": SimpleNamespace(slot=-16)})
        c.sections = [("write", 4), ("done", 5)]
        c.write_sections = [(0, 1)]
        c.repeat_bounds[5] = 1
        c.branch("==", 3, 0, "again")
        before = c.insns.copy()
        promote(c)
        self.assertEqual(c.insns, before)
        self.assertEqual(c.repeat_bounds, {5: 1})
