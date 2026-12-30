"""A literal can disappear only with a complete, single-entry use chain."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.sbpf import Assembler
from rb.word_ops import compact_words
from test_scalar_cleanup import OPTIONS, replay_words


SPLIT = """program split_quantity
checked integers
input quantity:u64 confirm:u64
account inventory mut owned crates:u64 units:u64
let crates:u64 = quantity / 4294967296
let units:u64 = quantity % 4294967296
inventory.crates = crates
inventory.units = units
require confirm == 1 else 888
accept
"""


def machine(operation="/", value=1 << 32):
    c = Assembler()
    c.verify_all = c.outlining = c.store_bounds = False
    c.sections, c.write_sections, c.fixed_store_checks = [], [], []
    c.const(3, value)
    c.alu(operation, 2, 3, reg=True)
    return c


class CompactWords(unittest.TestCase):
    def test_policy(self):
        blob = ir.encode(SPLIT)
        self.assertEqual(compile_program(blob, **OPTIONS), compile_program(blob, compact_words=False, **OPTIONS))
        for options in ({}, dict(register_alloc=True), dict(typed_ranges=True)):
            with self.assertRaisesRegex(ValueError, "compact words"):
                compile_program(blob, compact_words=True, **options)
        with self.assertRaisesRegex(ValueError, "compact words"):
            compile_program(blob, compact_words=1, **OPTIONS)
        with self.assertRaisesRegex(ValueError, "compact words"):
            bundle([(1, SPLIT)], compact_words=True, outline=True, **OPTIONS)

    def test_canonical_encoding(self):
        for op, k, expected, immediate in (("/", 63, 0x77, 63), ("*", 44, 0x67, 44),
                                         ("%", 31, 0x57, 0x7fffffff), ("%", 32, 0xbc, 0)):
            c = machine(op, 1 << k)
            compact_words(c)
            self.assertEqual([row[:5] for row in c.insns], [(expected, 2, 2 if op == "%" and k == 32 else 0,
                                                             0, immediate)])

    def test_shared_load_and_relocation(self):
        c = machine("%")
        c.mark("after_first")
        # A possible alternate entry cannot reuse our reaching literal.
        c.alu("/", 4, 3, reg=True)
        self.unchanged(c)
        c.labels.clear()
        c.mark("after_last")
        c.sections = [("start", 0), ("next", 4)]
        c.repeat_bounds[4] = 2
        compact_words(c)
        self.assertEqual([row[0] for row in c.insns], [0xbc, 0x77])
        self.assertEqual((c.labels["after_last"], c.sections[-1][1], c.repeat_bounds), (2, 2, {2: 2}))

    def unchanged(self, c):
        before = list(c.insns)
        compact_words(c)
        self.assertEqual(c.insns, before)

    def test_live_unsupported_and_protected(self):
        for n in (0, 13, (1 << 32) - 1, (1 << 63) + 1):
            self.unchanged(machine("/", n))
        self.unchanged(machine("%", 1 << 36))
        for slot in (1, 2):
            c = machine()
            c.labels["side"] = slot
            self.unchanged(c)
        c = machine()
        c.sections = [("protected", 0), ("returns", 3)]
        c.write_sections = [(0, 1)]
        self.unchanged(c)
        c = machine()
        c.check("==", 3, 1, 99)
        self.unchanged(c)
        c = machine()
        c.branch("==", 2, 1, "other")
        c.const(3, 7)
        c.mark("other")
        c.mov(0, 3)
        self.unchanged(c)
        c = machine()
        c.emit(0x85, imm=101)
        self.unchanged(c)
        c = machine()
        c.insns[2] = (0x3f, 3, 3, 0, 0, "div r3 by itself")
        self.unchanged(c)
        for flag in ("verify_all", "outlining", "store_bounds", "leaves", "fixed_store_checks"):
            c = machine()
            setattr(c, flag, True)
            self.unchanged(c)

    def test_one_literal_across_source_lines(self):
        def pair():
            c = machine("%")
            c.store(10, -8, 2)
            c.load(2, 10, -16)
            c.alu("/", 2, 3, reg=True)
            c.sections = [("line 7 let", 0), ("line 8 let", 4), ("returns", 6)]
            return c

        c = pair()
        compact_words(c)
        self.assertEqual([r[0] for r in c.insns], [0xbc, 0x7b, 0x79, 0x77])
        self.assertEqual([pc for _, pc in c.sections], [0, 2, 4])
        c = pair()
        c.labels["incoming"] = 4
        self.unchanged(c)
        c = pair()
        c.write_sections = [(1, 2)]
        self.unchanged(c)
        c = pair()
        c.sections[1] = ("line 8 let", 1)
        self.unchanged(c)

    @unittest.skipUnless(find_spec("solders"), "requires signed LiteSVM")
    def test_signed_split(self):
        blob = ir.encode(SPLIT)
        images = [compile_program(blob, compact_words=flag, **OPTIONS)[0] for flag in (False, True)]
        self.assertLess(len(images[1]), len(images[0]))
        initial = (3, 5)
        for n in (0, 1 << 31, (1 << 32)-1, 1 << 32, (1 << 63)+1, (1 << 64)-1):
            for ok in (0, 1):
                (a, old), (b, new) = [replay_words(im, initial, (n, ok)) for im in images]
                self.assertEqual(a, b)
                self.assertLessEqual(new, old)
                self.assertEqual(a[2], 5000)
                if ok:
                    self.assertIsNone(a[0])
                else:
                    self.assertIn("888", a[0])
                expected = divmod(n, 1 << 32) if ok else initial
                self.assertEqual(a[1].data, pack("<2Q", *expected))

    @unittest.skipUnless(find_spec("z3"), "requires Z3")
    def test_machine_identities(self):
        import z3 as z
        x = z.BitVec("unsigned_operand", 64)
        for bits in range(31, 64):
            n = 1 << bits
            different = [z.UDiv(x, n) != z.LShR(x, bits), x*n != x << bits]
            if bits in (31, 32):
                different.append(z.URem(x, n) != (x & (n-1)))
            solver = z.Solver()
            solver.add(z.Or(*different))
            self.assertEqual(solver.check(), z.unsat, bits)
