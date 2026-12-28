"""Existing checked declarations take priority over entry reads."""
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from test_compact_families import LiteSVM, execute


NAMES = ("wire8", "wire64", "wire_len", "key_word", "rent_minimum")
QUOTE = """program quote
checked integers
input space:u64 extra:u64
account state signer mut owned amount:u64
{modifier}fn {name}(k:u64) -> u64 = k + 1
require extra > 0 else 715
let charge = {name}(space)
state.amount = charge + extra
accept
"""
POINTS = """program points
checked integers
struct {name} value:u64
input n:u64 limit:u64
account state signer mut owned total:u64
let credit = {name}(n)
state.total = state.total + credit.value
require state.total <= limit else 718
accept
"""
READS = """program readings
checked integers
input header:u64 offset:u64
account state signer mut owned size_seen:u64 first:u64 word:u64 key_part:u64
state.size_seen = wire_len()
state.first = wire8(0)
state.word = wire64(offset)
state.key_part = key_word(state, 3)
accept
"""


class EntryNames(unittest.TestCase):
    def test_declarations_compile_without_falling_back_to_reads(self):
        for name in NAMES:
            with self.subTest(name=name):
                compile_program(ir.encode(POINTS.format(name=name)))
                for modifier in ("", "native "):
                    compile_program(ir.encode(QUOTE.format(name=name, modifier=modifier)))
        # The intrinsic takes no arguments, the local declaration takes one.
        source = QUOTE.format(name="wire_len", modifier="")
        with self.assertRaisesRegex(ValueError, "function signature mismatch"):
            ir.encode(source.replace("wire_len(space)", "wire_len()"))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_local_functions_and_constructors(self):
        initial = pack("<Q", 19)
        for name in NAMES:
            for modifier in ("", "native "):
                with self.subTest(name=name, modifier=modifier):
                    image, _ = compile_program(ir.encode(QUOTE.format(name=name, modifier=modifier)))
                    self.assertEqual(execute(image, pack("<QQ", 7, 1), initial)[0][:2], (None, pack("<Q", 9)))
                    # The earlier guard wins even if the local addition would overflow.
                    for extra, code in ((0, 715), (1, 11)):
                        receipt, _ = execute(image, pack("<QQ", 2**64 - 1, extra), initial)
                        self.assertIn(f"Custom({code})", receipt[0])
                        self.assertEqual(receipt[1], initial)
            with self.subTest(record=name):
                image, _ = compile_program(ir.encode(POINTS.format(name=name)))
                self.assertEqual(execute(image, pack("<QQ", 7, 26), initial)[0][:2], (None, pack("<Q", 26)))
                receipt, _ = execute(image, pack("<QQ", 7, 25), initial)
                self.assertIn("Custom(718)", receipt[0])
                self.assertEqual(receipt[1], initial)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_undeclared_reads_keep_bounds_and_account_key(self):
        from solders.keypair import Keypair
        image, _ = compile_program(ir.encode(READS))
        key = bytes(Keypair.from_seed(bytes([34]) * 32).pubkey())
        initial = bytes(32)
        header = 0x11223344556677AB
        self.assertEqual(execute(image, pack("<QQ", header, 0), initial)[0][:2],
                         (None, pack("<QQQ", 16, 0xAB, header) + key[24:]))
        receipt, _ = execute(image, pack("<QQ", header, 9), initial)
        self.assertIn("Custom(8)", receipt[0])
        self.assertEqual(receipt[1], initial)
