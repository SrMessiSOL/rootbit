"""Surviving values at high register pressure. VM replays live in the CI matrix."""
from random import Random
from types import SimpleNamespace
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dev import simulate
from rb.dispatch import bundle
from rb.frame_registers import LD, ST, TEMPS, _reuse_sources, promote
from rb.sbpf import FP, elf
from test_frame_differential import DATA, FIELDS, MASK
from test_frame_registers import body
from test_scalar_cleanup import LEDGER, OPTIONS


class SourceReuse(unittest.TestCase):
    def test_explicit_policy(self):
        blob = ir.encode(LEDGER)
        for build, arg in ((compile_program, blob), (bundle, [(1, LEDGER)])):
            for options in (dict(source_reuse=True), dict(source_reuse=1, frame_registers=True)):
                with self.assertRaisesRegex(ValueError, "source reuse"):
                    build(arg, **OPTIONS, **options)
        self.assertEqual(compile_program(blob, **OPTIONS, frame_registers=True),
                         compile_program(blob, **OPTIONS, frame_registers=True, source_reuse=False))

    def test_pressure_without_a_free_register(self):
        c = body()
        c.store(FP, -8, 2)
        c.check("==", 4, 1, 99)
        c.load(3, FP, -8)
        for reg in (0, 4, 5, 2, 3):
            c.store(FP, -16, reg)
        c.sections = [("input", 0), ("output", 3)]
        c.source_reuse = True
        promote(c)
        self.assertEqual(c.sections[-1], ("output", 2))
        self.assertEqual(c.insns[0][3], c.failures[99])
        self.assertEqual(c.insns[1][:3], (0xbf, 3, 2))
        self.assertFalse(any(op in (LD, ST) and off == -8 for op, _, _, off, *_ in c.insns))

    def test_register_copy_keeps_value_after_original_clobber(self):
        c = body()
        c.store(FP, -8, 2)
        c.mov(4, 2)
        c.const(2, 7)
        c.load(4, FP, -8)
        c.store(FP, -16, 4)
        expected = [c.insns[i] for i in (1, 2, 4)]
        _reuse_sources(c)
        self.assertEqual(c.insns, expected)

    def test_barriers_and_changed_sources(self):
        for barrier in (lambda c: c.mark("other"), lambda c: c.load(3, 4),
                        lambda c: c.store(FP, -6, 4, 2), lambda c: c.load(4, FP, -8, 4),
                        lambda c: c.store(4, 0, 3), lambda c: c.emit(0x85, imm=77),
                        lambda c: c.emit(0xff), lambda c: c.emit(0xbc, 2, 2),
                        lambda c: c.emit(0x67, 2, imm=1), lambda c: c.emit(0x77, 2, imm=1),
                        lambda c: c.alu("^", 2, 7), lambda c: c.const(2, 42),
                        lambda c: c.load(2, FP, -16), lambda c: c.mov(2, 3),
                        lambda c: c.branch("!=", 2, 0, "end")):
            c = body()
            c.store(FP, -8, 2)
            barrier(c)
            c.load(2, FP, -8)
            c.mark("end")
            before = list(c.insns)
            _reuse_sources(c)
            self.assertEqual(c.insns, before)

    def test_protected_and_account_slots(self):
        for attr in ("accounts", "group", "lookup_accounts", "protected"):
            c = body()
            c.p = SimpleNamespace()
            c.store(FP, -8, 2)
            c.load(2, FP, -8)
            if attr == "protected":
                c.sections = [("write", 0), ("end", 2)]
                c.write_sections = [(0, 1)]
            else:
                setattr(c if attr == "lookup_accounts" else c.p, attr, {"a": SimpleNamespace(slot=-8)})
            before = list(c.insns)
            _reuse_sources(c)
            self.assertEqual(c.insns, before)
            c.source_reuse = True
            promote(c)
            self.assertEqual(c.insns, before, attr)

    def test_keep_save_for_other_observers(self):
        for observer in ("partial", "call", "loop", "indirect", "later", "clobber"):
            c = body()
            c.mark("top")
            if observer == "loop":
                c.load(4, FP, -8)
            c.const(2, 7)
            c.store(FP, -8, 2)
            c.load(2, FP, -8)
            if observer == "partial":
                c.load(3, FP, -4, 4)
            elif observer == "call":
                c.emit(0x85, imm=77)
            elif observer == "indirect":
                c.load(4, 5)
            elif observer == "loop":
                c.repeat_bounds[len(c.insns)] = 1
                c.branch("==", 2, 7, "top")
            else:
                if observer == "later":
                    c.mark("join")
                else:
                    c.const(2, 42)
                c.load(3, FP, -8)
            _reuse_sources(c)
            self.assertIn((ST, FP, 2, -8), [row[:4] for row in c.insns])
            if observer == "loop":
                self.assertEqual(c.repeat_bounds, {len(c.insns)-1: 1})


def oracle(x, y, confirm, rounds):
    before = dict(left=x, right=y, total=71, confirm=confirm)
    total = x + y
    if total > MASK:
        return before, before, 811
    if confirm == 2:
        return before, before, 813
    if not confirm:
        return before, before, 812
    acc = total
    for bias, shift in rounds:
        acc = (acc + bias) % (1 << 64)
        x, y = ((x ^ acc) + y // (2 ** shift)) % (1 << 64), y ^ acc
    return before, dict(left=x, right=y, total=total, confirm=confirm), 0


def run_block(seed, pressure, reuse, wrong=False):
    rng = Random(seed)
    x, y, acc, tmp, extra = rng.sample(TEMPS, 5)
    confirm = extra if pressure else 6
    a, b = rng.sample((-8, -16, -128, -400, -4096), 2)
    rounds = [(rng.getrandbits(31), rng.randint(1, 63)) for _ in range(rng.randint(1, 5))]
    c = body()
    c.sections = [("update", 0)]
    account = SimpleNamespace(flags={"mut"}, size=32, fields=FIELDS, slot=None)
    c.p = SimpleNamespace(pdas={}, body=[], accounts={"pair": account}, input_size=0, inputs={})
    c.load(x, 1, DATA)
    c.load(y, 1, DATA+8)
    c.load(confirm, 1, DATA+24)
    c.mov(acc, x)
    c.alu("+", acc, y, reg=True)
    c.check("<", acc, x, 811, reg=True)
    c.store(1, DATA+16, acc)
    for bias, shift in rounds:
        c.const(tmp, bias)
        c.store(FP, a, x)
        c.store(FP, b, y)
        c.check("==", confirm, 2, 813)
        c.alu("+", acc, tmp, reg=True)
        c.load(tmp, FP, a)
        c.alu("^", tmp, acc, reg=True)
        c.load(x, FP, b)
        c.emit(0x77, x, imm=shift)
        c.alu("+", x, tmp, reg=True)
        c.alu("^", y, acc, reg=True)
    if wrong:
        c.alu("^", x, 1)
    c.store(1, DATA, x)
    c.check("==", confirm, 0, 812)
    c.store(1, DATA+8, y)
    c.source_reuse = reuse
    promote(c)
    image = elf(c.link()[0])
    args = rng.getrandbits(63), rng.getrandbits(63)
    costs = []
    for inputs in ((*args, 1), (MASK, 0, 1), (*args, 2), (MASK, 1, 2), (*args, 0)):
        before, after, error = oracle(*inputs, rounds)
        case = dict(accounts={"pair": before}, status=error,
                    expect={f"pair.{field}": value for field, value in after.items()})
        costs.append(simulate(c, image, case)["local_cu"])
    return len(image), costs


class SourceDifferential(unittest.TestCase):
    def test_overlapping_saves(self):
        for pressure in (False, True):
            smaller = 0
            for seed in range(64):
                with self.subTest(seed=seed, pressure=pressure):
                    old, base = run_block(seed, pressure, False)
                    new, trial = run_block(seed, pressure, True)
                    self.assertLessEqual(new, old)
                    smaller += new < old
                    for a, b in zip(base, trial, strict=True):
                        self.assertLessEqual(b, a)
            if pressure:
                self.assertGreater(smaller, 0)

    def test_wrong_write_fails_oracle(self):
        for enabled in (False, True):
            with self.assertRaisesRegex(ValueError, "wrong state pair.left"):
                run_block(19, True, enabled, wrong=True)
