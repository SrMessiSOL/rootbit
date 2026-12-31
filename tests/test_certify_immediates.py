"""Issue #48. Compare decoded immediate words with the same bytes in LiteSVM."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb import ir
from rb.language import Program
from rb.sbpf import elf
from test_compact_families import LiteSVM, execute


# Only the fixed entry layout is used. The instructions below are independent
# of the compiler's choice of constant encoding or register allocation.
LAYOUT = """program counter
checked integers
input step:u64
account state signer mut owned count:u64
state.count = state.count + step
accept
"""


def wide(reg, value):
    return [(0x18, reg, 0, value & 0xffffffff), (0, 0, 0, value >> 32)]


def probes():
    # Raw imm32 bits and the expected 64-bit pattern, recorded independently.
    for bits, expected in ((0x7fffffff, 0x000000007fffffff),
                           (0x80000000, 0xffffffff80000000),
                           (0xffffffff, 0xffffffffffffffff)):
        # MOV64_IMM followed by JEQ_REG against a full two-slot literal.
        for other in (expected, expected ^ (1 << 63)):
            yield ("mov", bits, other), [
                (0xb7, 2, 0, bits), *wide(3, other), (0x1d, 0x32, 1, 0)
            ], other == expected
        # JGT_IMM with a separately loaded unsigned operand. In particular
        # zero is never greater than the all-ones word.
        for left in (0, expected, expected + 1 if bits != 0xffffffff else expected - 1):
            yield ("jgt", bits, left), [
                *wide(2, left), (0x25, 2, 1, bits)
            ], left > expected


def images():
    for name, body, taken in probes():
        ops = [(0xb7, 0, 0, 0), *body, (0xb7, 0, 0, 41), (0x95, 0, 0, 0)]
        yield name, elf(b"".join(pack("<BBhI", *row) for row in ops)), taken


class ImmediateWords(unittest.TestCase):
    @unittest.skipUnless(find_spec("z3"), "requires z3-solver")
    def test_immediate_words(self):
        import z3
        from rb.checks.promise_vm import entry, execute as symbolic

        layout = Program(ir.encode_typed(LAYOUT)[0])
        for name, image, taken in images():
            with self.subTest(probe=name):
                code, memory, _, fields, _ = entry(layout, image)
                paths = list(symbolic(code, memory, fields))
                self.assertEqual(len(paths), 1)
                guard, result, _ = paths[0]
                self.assertTrue(z3.is_true(z3.simplify(guard)))
                self.assertEqual(z3.simplify(result).as_long(), 0 if taken else 41)

    @unittest.skipIf(LiteSVM is None, "requires solders")
    def test_immediate_words_in_litesvm(self):
        for name, image, taken in images():
            with self.subTest(probe=name):
                (error, state, _, _), _ = execute(image, bytes(8), bytes(8))
                self.assertEqual(state, bytes(8))
                if taken:
                    self.assertIsNone(error)
                else:
                    self.assertIn("Custom(41)", error)
