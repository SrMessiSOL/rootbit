"""Proof boundaries for checked word lifetimes and carry comparisons."""
import ast
from itertools import product
from struct import pack
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from rb import ir, opt
from rb.compiler import compile_program
from rb.registers import input_reads, liveness, retire_private
from rb.sbpf import FP, LOG64
from rb.typed_ranges import Facts
from test_compact_families import LiteSVM, execute, word
from test_registers import assembler


CARGO = """program cargo
checked integers
input a:u64 b:u64 c:u64 d:u64
account out signer mut owned total:u64
require a <= 65000 else 710
require b <= 65000 else 711
require c <= 65000 else 712
let mass = a*7+b*11+c*23
out.total = mass
require d != 0 else 713
accept
"""
BANK = """program bank
checked integers
input x:u256 y:u256
account out signer mut owned total:u256
out.total = x + y
accept
"""
CONVERSION = """program converter
checked integers
input x:u128 y:u64
account out signer mut owned total:u128
out.total = x / u128(3)
require y > 0 else 717
accept
"""
OPTS = dict(compact_math=True, register_alloc=True, typed_ranges=True)


def expr(text):
    return ast.parse(text, mode="eval").body


class WordProofs(unittest.TestCase):
    def test_carry_edges(self):
        f = Facts(SimpleNamespace(inputs={"x": (0, "u64"), "y": (8, "u64")}))
        f.bind("room", expr(f"{opt.MAX} - y"))
        f.enter(expr("x > room"))
        self.assertTrue(f.safe(expr("x - room - 1")))
        self.assertFalse(f.safe(expr("x - room - 2")))
        self.assertFalse(f.safe(expr("x + y")))
        f.otherwise()
        self.assertTrue(f.safe(expr("y + x")))
        self.assertFalse(f.safe(expr("x - room - 1")))
        f.leave()
        self.assertFalse(f.safe(expr("x + y")))
        f.enter(expr("x >= room"))
        self.assertFalse(f.safe(expr("x - room - 1")))
        f.leave()
        f.bind("different", expr(f"{opt.MAX} - z"))  # z is mutable
        f.enter(expr("x <= different"))
        self.assertFalse(f.safe(expr("x + z")))

    def test_two_word_nonzero_requires_total_operands(self):
        f = Facts(SimpleNamespace(inputs={"x": (0, "u64")}))
        def known(s):
            return f.proves([], 0, expr(s))
        self.assertFalse(known("x | 0 != 0"))
        self.assertFalse(known("1 | (x + 1) != 0"))
        self.assertFalse(known("0 | 0 != 0"))
        self.assertTrue(known("1 | x != 0"))
        f.enter(expr("x > 0"))
        self.assertTrue(known("x | 0 != 0"))
        f.leave()
        self.assertFalse(known("x | 0 != 0"))


class SpillProofs(unittest.TestCase):
    def test_input_pointer_in_memory_and_alias_loss(self):
        for alias in (True, False):
            c = assembler()
            c.store(FP, -8, 1)
            c.store(FP, -16, 5)
            c.store(4 if alias else 1, 0, 3)
            c.load(3, FP, -8)
            c.load(2, 3, 0)
            self.assertEqual(4 in input_reads(c), not alias)
            retire_private(c)
            self.assertEqual(len(c.insns), 5 if alias else 4)

    def test_branch_and_backedge(self):
        c = assembler()
        c.mov(3, 1)
        c.branch("==", 2, 0, "join")
        c.mov(3, FP)
        c.mark("join")
        c.load(2, 3, 0)
        self.assertFalse(input_reads(c))
        c = assembler()
        c.mark("again")
        c.load(2, 1, 0)
        c.mov(1, FP)
        c.branch("!=", 2, 0, "again")
        self.assertFalse(input_reads(c))

    def test_terminal_log_observes_every_argument(self):
        c = assembler()
        c.store(FP, -8, 3)
        c.load(2, 1, 8)
        c.load(5, FP, -8)
        c.syscall(LOG64)
        self.assertEqual(liveness(c, input_reads(c))[-2] & 0x3e, 0x3e)
        before = c.insns.copy()
        retire_private(c)
        self.assertEqual(c.insns, before)

    def test_short_operand_boundaries(self):
        for boundary in ("plain", "alias", "join", "protected", "observer"):
            c = assembler()
            c.load(2, 1, 0)
            if boundary == "join":
                c.branch("==", 2, 0, "middle")
            c.store(FP, -8, 2)
            c.load(2, FP if boundary == "alias" else 1, -8 if boundary == "alias" else 8)
            if boundary == "join":
                c.mark("middle")
            c.alu("*", 2, 7)
            c.store(FP, -16, 2)
            c.load(2, FP, -8)
            c.load(3, FP, -16)
            c.alu("+", 2, 3, reg=True)
            if boundary == "protected":
                c.sections = [("protected", 2), ("end", 3)]
                c.write_sections = [(0, 1)]
            if boundary == "observer":
                c.load(4, FP, -8)
            before = c.insns.copy()
            retire_private(c)
            if boundary == "plain":
                self.assertEqual(len(c.insns), len(before) - 4)
                self.assertEqual([ins[1] for ins in c.insns], [2, 3, 3, 2])
            else:
                self.assertEqual(c.insns, before)


@unittest.skipIf(LiteSVM is None, "solders required")
class SignedArithmetic(unittest.TestCase):
    def pair(self, source):
        blob = ir.encode(source)
        before = compile_program(blob, False)[0]
        image = compile_program(blob, **OPTS)[0]
        self.assertLess(len(image), len(before))
        return before, image

    def check(self, pair, data, initial, expected, error=11):
        a, b = [execute(img, data, initial) for img in pair]
        self.assertEqual(a[0], b[0])
        if expected is None:
            self.assertIn(f"Custom({error})", b[0][0])
            self.assertEqual(b[0][1], initial)
        else:
            self.assertEqual(b[0][:2], (None, expected))
        self.assertLessEqual(b[1], a[1])

    def test_weighted_inventory(self):
        with patch("rb.registers.retire_private"):
            previous = compile_program(ir.encode(CARGO), **OPTS)[0]
        _, image = self.pair(CARGO)
        self.assertLess(len(image), len(previous))
        for a, b, c, d, err in ((10, 20, 30, 1, None), (65000, 1, 2, 0, 713),
                                 (65001, 70000, 9, 0, 710), (1, 65001, 2, 1, 711)):
            expected = None if err else word(a * 7 + b * 11 + c * 23, 64)
            self.check((previous, image), pack("<4Q", a, b, c, d), b"Q" * 8, expected, err)

    def test_checked_carry_and_borrow(self):
        for bits, op in product((128, 256), ("+", "-")):
            pair = self.pair(BANK.replace("u256", f"u{bits}").replace(" + ", f" {op} "))
            limit = 1 << bits
            for x, y in product((0, 1, opt.MAX, 1 << 64, limit - 1), repeat=2):
                value = x + y if op == "+" else x - y
                expected = word(value, bits) if 0 <= value < limit else None
                self.check(pair, word(x, bits) + word(y, bits), b"Q" * (bits // 8), expected)

    def test_conversion_and_late_rollback(self):
        pair = self.pair(CONVERSION)
        for x, y in product((0, 1, 2**99, 2**128 - 1), (0, 1)):
            expected = word(x // 3) if y else None
            self.check(pair, word(x) + word(y, 64), b"Q" * 16, expected, 717)
