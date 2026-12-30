"""Exercise overlapping frame lifetimes against a two-word integer recurrence.

These generated machine blocks use the instruction interpreter. Signed
transaction, fee and runtime evidence belongs to the separate VM replays.
"""
from random import Random
from types import SimpleNamespace
import unittest

from rb.dev import simulate
from rb.frame_registers import promote
from rb.sbpf import Assembler, FP, elf


MASK = (1 << 64) - 1
FIELDS = {name: (88+8*i, "u64") for i, name in enumerate(("left", "right", "total", "confirm"))}
DATA = 8 + 88  # one account, following the number of accounts and record header


def model(x, y, confirm, rounds, pressure):
    before = dict(left=x, right=y, total=71, confirm=confirm)
    total = x + y
    if total > MASK:
        return before, before, 811
    if not confirm:
        return before, before, 812
    for salt, shift, bias in rounds:
        shifted = y * 2**shift if shift > 0 else y // 2**(-shift)
        low = (x ^ salt) % (1 << 32)
        x, y = (y + low + (bias if pressure else 0)) & MASK, (x ^ shifted ^ (total if pressure else 0)) & MASK
    return before, dict(left=x, right=y, total=total, confirm=confirm), 0


def block(regs, slots, rounds, pressure, wrong=False):
    c = Assembler()
    account = SimpleNamespace(flags={"mut"}, size=32, fields=FIELDS)
    c.p = SimpleNamespace(pdas={}, body=[], accounts={"pair": account}, input_size=0, inputs={})
    c.sections, c.write_sections, c.fixed_store_checks = [("pair", 0)], [], []
    c.verify_all = c.outlining = c.store_bounds = False
    x, y, total, tmp, keep = regs
    a, b = slots
    c.load(x, 1, DATA)
    c.load(y, 1, DATA + 8)
    c.load(6, 1, DATA + 24)
    c.mov(total, x)
    c.alu("+", total, y, reg=True)
    c.check("<", total, x, 811, reg=True)
    c.store(1, DATA + 16, total)
    for salt, shift, bias in rounds:
        # Under pressure both extra registers survive the overlapping
        # spills. Otherwise either can hold a promoted word.
        if pressure:
            c.const(keep, bias)
        c.store(FP, a, x)
        c.store(FP, b, y)
        c.mov(tmp, x)
        c.alu("^", tmp, salt)
        c.emit(0xbc, tmp, tmp)
        c.alu("+", y, tmp, reg=True)
        c.load(x, FP, b)
        c.emit(0x67 if shift > 0 else 0x77, x, imm=abs(shift))
        c.load(tmp, FP, a)
        c.alu("^", x, tmp, reg=True)
        if pressure:
            c.alu("+", y, keep, reg=True)
            c.alu("^", x, total, reg=True)
        x, y = y, x
    if wrong:
        c.alu("^", x, 1)
    c.store(1, DATA, x)
    c.check("==", 6, 0, 812)
    c.store(1, DATA + 8, y)
    return c


def replay(seed, pressure, optimize, wrong=False):
    rng = Random(seed)
    regs = rng.sample((0, 2, 3, 4, 5), 5)
    slots = rng.sample((-8, -16, -128, -400, -4096), 2)
    rounds = [(rng.getrandbits(31), rng.choice((-63, -32, -1, 1, 32, 63)), rng.getrandbits(31))
              for _ in range(rng.randint(1, 6))]
    c = block(regs, slots, rounds, pressure, wrong)
    if optimize:
        promote(c)
    image = elf(c.link()[0])
    # Include two failures at once to distinguish the first error, and
    # a failure after stores to distinguish rollback from partial commit.
    values = rng.getrandbits(63), rng.getrandbits(63)
    costs = []
    for x, y, confirm in ((*values, 1), (MASK, 0, 1), (*values, 0), (MASK, 1, 0)):
        before, after, status = model(x, y, confirm, rounds, pressure)
        case = dict(accounts={"pair": before}, status=status,
                    expect={"pair." + key: value for key, value in after.items()})
        costs.append(simulate(c, image, case)["local_cu"])
    return len(image), costs


class FrameDifferential(unittest.TestCase):
    def test_overlapping_lifetimes(self):
        for pressure in (False, True):
            smaller = 0
            for seed in range(96):
                with self.subTest(seed=seed, pressure=pressure):
                    size, costs = replay(seed, pressure, False)
                    new_size, new_costs = replay(seed, pressure, True)
                    self.assertLessEqual(new_size, size)
                    smaller += new_size < size
                    for old, new in zip(costs, new_costs, strict=True):
                        self.assertLessEqual(new, old)
            self.assertGreater(smaller, 0)

    def test_common_wrong_result(self):
        for optimize in (False, True):
            with self.assertRaisesRegex(ValueError, "wrong state pair.left"):
                replay(7, False, optimize, wrong=True)
