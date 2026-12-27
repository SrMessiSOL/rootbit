"""Contract for repeated private word loads in checked expressions.

Keep ordinary Rootbit reads, conversions and guards in source order. With
typed ranges and register allocation enabled together, a second full-word
load into the same register can disappear only while the register and the
aligned frame word still agree. A matching spill also establishes equality.
Calls, unknown effects, potential aliases, control-flow entries and protected
write intervals end the proof. Keep a spill whenever another path or observer
can still read it. Preserve complete success and failure receipts, including
the first error and rollback. Neither option alone changes its old behavior.
"""
from importlib.util import find_spec
from pathlib import Path
import unittest
from unittest.mock import patch

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.registers import allocate
from rb.sbpf import FP
from scale.matrix.simple import programs
from test_compact_families import LiteSVM, SENSOR, execute, wire
from test_registers import assembler
from tools.profile_elf import profile


def handler():
    c = assembler()
    c.typed_ranges = c.register_alloc = True
    return c


class WordReuse(unittest.TestCase):
    def test_both_options_required(self):
        blob = ir.encode(SENSOR)
        with patch("rb.registers.reuse_words") as reuse:
            compile_program(blob)
            compile_program(blob, typed_ranges=True)
            compile_program(blob, register_alloc=True)
            compile_program(blob, False, typed_ranges=True, register_alloc=True)
            reuse.assert_not_called()
            compile_program(blob, typed_ranges=True, register_alloc=True)
            reuse.assert_called_once()

    def test_other_observer_keeps_the_store(self):
        c = handler()
        c.store(FP, -8, 2)
        c.store(FP, -16, 4)
        c.check("==", 2, 7, 6100)
        c.load(2, FP, -8)
        c.load(3, FP, -8)
        c.emit(0x85)
        original = c.insns.copy()
        allocate(c)
        self.assertEqual(c.insns, original[:3] + original[4:])

    def test_invalidation(self):
        for reason, effect in (
            ("join", lambda c: c.mark("target")),
            ("call", lambda c: c.emit(0x85)),
            ("unknown", lambda c: c.emit(0x87, 2)),
            ("register", lambda c: c.alu("+", 2, 1)),
            ("different load", lambda c: c.load(2, FP, -16)),
            ("indirect", lambda c: c.store(1, 0, 4)),
            ("narrow", lambda c: c.store(FP, -7, 4, 1)),
            ("unaligned", lambda c: c.store(FP, -12, 4)),
            ("overwrite", lambda c: c.store(FP, -8, 4)),
        ):
            with self.subTest(reason=reason):
                c = handler()
                c.load(2, FP, -8)
                effect(c)
                c.load(2, FP, -8)
                c.emit(0x85)  # Keep every word observable.
                original = c.insns.copy()
                allocate(c)
                self.assertEqual(c.insns, original)

    def test_do_not_cross_or_edit_write_intervals(self):
        c = handler()
        c.load(2, FP, -8)
        c.load(2, FP, -8)
        c.load(2, FP, -8)
        c.store(FP, -16, 4)
        c.load(2, FP, -8)
        c.load(2, FP, -8)
        c.sections = [("write", 2), ("end", 5)]
        c.write_sections = [(0, 1)]
        original = c.insns.copy()
        allocate(c)
        self.assertEqual(c.insns, original[:1] + original[2:])
        self.assertEqual(c.sections, [("write", 1), ("end", 4)])

    def test_loop_entry_and_latch(self):
        c = handler()
        c.load(2, FP, -8)
        c.mark("again")
        c.load(2, FP, -8)
        c.load(2, FP, -8)
        c.alu("+", 2, 1)
        c.repeat_bounds[len(c.insns)] = 3
        c.branch("<", 2, 4, "again")
        original = c.insns.copy()
        allocate(c)
        self.assertEqual(c.insns, original[:2] + original[3:])
        self.assertEqual(c.labels, {"again": 1})
        self.assertEqual(c.repeat_bounds, {3: 3})

    @unittest.skipUnless(find_spec("z3"), "Z3 required")
    def test_linked_dynamic_write(self):
        from tools.check_bundle import check_bundle
        routes = [(7, SENSOR)]
        opts = dict(**wire(SENSOR), register_alloc=True, typed_ranges=True,
                    compact_math=True, long_dispatch=True, outline=True, repeats=True)
        image = bundle(routes, **opts)
        self.assertEqual(len(check_bundle(routes, image, **opts)["handlers"][0]["sites"]), 1)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_narrowing_and_late_rollback(self):
        fixtures = {p.name: p for p in programs()}
        for name in ("Palette", "Code entry"):
            with self.subTest(name=name):
                fixture = fixtures[name]
                blob = ir.encode((Path(ir.__file__).parents[1] / fixture.path).read_text())
                opts = dict(compact_math=True, register_alloc=True, typed_ranges=True)
                control = compile_program(blob, False)[0]
                with patch("rb.registers.reuse_words"):
                    before = compile_program(blob, **opts)[0]
                after = compile_program(blob, **opts)[0]
                self.assertLess(len(after), len(before))
                self.assertLess(profile(after)["stack_loads"], profile(before)["stack_loads"])
                if name == "Palette":
                    self.assertLess(profile(after)["stack_stores"], profile(before)["stack_stores"])
                saved = 0
                for case in fixture.cases:
                    reference, old, new = [execute(image, case.data, case.before)
                                           for image in (control, before, after)]
                    self.assertEqual(reference[0], old[0])
                    self.assertEqual(old[0], new[0])
                    self.assertEqual(new[0][1], case.after)
                    if case.error is None:
                        self.assertIsNone(new[0][0])
                    else:
                        self.assertIn(f"Custom({case.error})", new[0][0])
                    self.assertLessEqual(new[1], old[1])
                    saved += old[1] - new[1]
                self.assertGreater(saved, 0)
