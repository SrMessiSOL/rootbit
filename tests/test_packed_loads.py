"""Exact adjacent byte reconstruction, including reads after an update."""
import ast
from struct import pack
import unittest

from rb import ir
from rb.compiler import Compiler, compile_program
from rb.dispatch import bundle
from rb.language import Program
from rb.packed_loads import field
from test_compact_families import LiteSVM, execute


FARES = """program fares
checked integers
input tag:u8 fresh:u16
account ticket signer mut owned prefix fee:u64 code:u8 units:u16
require tag == 2 else 691
ticket.fee = ticket.fee + u64(ticket.units)
ticket.units = fresh
require ticket.units != 0 else 692
ticket.fee = ticket.fee + u64(ticket.units)
accept
"""
GRADE = """program grade
checked integers
input tag:u8 sample:u64
account row signer mut owned target:u32 total:u64
require sample != 0 else 641
require row.target <= 4294967294 else 642
row.total = sample + u64(row.target)
accept
"""
MAX = 2**64 - 1


class PackedFields(unittest.TestCase):
    def test_explicit_policy_and_machine_widths(self):
        for opts in (dict(packed_loads=True), dict(typed_ranges=True, packed_loads=1)):
            with self.assertRaisesRegex(ValueError, "packed loads"):
                compile_program(ir.encode(GRADE), **opts)
            with self.assertRaisesRegex(ValueError, "packed loads"):
                bundle([(2, FARES)], **opts)
        for source, width, offset, count in ((FARES, 16, 97, 3), (GRADE, 32, 88, 2)):
            raw = ir.encode(source)
            self.assertEqual(compile_program(raw, False, typed_ranges=True),
                             compile_program(raw, False, typed_ranges=True, packed_loads=True))
            _, asm = compile_program(raw, typed_ranges=True, packed_loads=True)
            self.assertEqual(asm.count(f"ld{width} r2, [r6+{offset}]"), count)

    def test_noncanonical_terms_and_roles_are_excluded(self):
        src = """program bytesets
checked integers
input tag:u8
account x owned a:u8 b:u8 c:u8 d:u8
account y owned a:u8 b:u8
accept
"""
        c = Compiler(Program(ir.encode(src)))

        def match(expr):
            return field(c, ast.parse(expr, mode="eval").body)

        self.assertEqual(match("x.a*1 + x.b*256"), (c.p.accounts["x"], 88, 2))
        for expr in ("x.a*1 + y.b*256", "x.b*1 + x.a*256", "x.a*1 + x.c*256",
                     "x.a*1 + x.a*256", "x.a*1 + x.b*255", "x.a*1 + x.b*tag",
                     "x.a*1 + x.b*256 + x.c*65536", "x.a*1 + x.b*256 + x.c*65536 + x.d*16777215",
                     "x.a*1 - x.b*256", "x.a*1 + x.b*256 + 1"):
            with self.subTest(expr=expr):
                self.assertIsNone(match(expr))
        c.p.accounts["x"].size = 1
        self.assertIsNone(match("x.a*1 + x.b*256"))


@unittest.skipIf(LiteSVM is None, "install solders")
class SignedFields(unittest.TestCase):
    def compare(self, pair, data, initial, want, saved):
        self.assertLess(len(pair[1]), len(pair[0]))
        (old, before), (new, after) = [execute(im, data, initial) for im in pair]
        self.assertEqual(old, new)
        if type(want) is int:
            self.assertIn(f"Custom({want})", new[0])
            self.assertEqual(new[1], initial)
        else:
            self.assertEqual(new[:2], (None, want))
        if saved:
            self.assertLess(after, before)
        else:
            self.assertEqual(after, before)

    def images(self, source):
        for allocate in (False, True):
            opts = dict(typed_ranges=True, register_alloc=allocate)
            yield [compile_program(ir.encode(source), packed_loads=flag, **opts)[0] for flag in (False, True)]
            yield [bundle([(2, FARES), (3, GRADE)], packed_loads=flag, decode_first=True,
                          compact_predicates=True, **opts) for flag in (False, True)]

    def test_prefix_unaligned_read_write_read_and_rollback(self):
        for pair in self.images(FARES):
            for start, units, fresh, tail, error in (
                (1, 65535, 1, b"", None), (0, 1, 65535, bytes(range(13)), None),
                (999, 1, 0, b"", 692), (MAX, 1, 0, b"", 11), (MAX-1, 1, 1, b"", 11),
            ):
                initial = pack("<QBH", start, 77, units)+tail
                want = error or pack("<QBH", start+units+fresh, 77, fresh)+tail
                self.compare(pair, pack("<BH", 2, fresh), initial, want, True)
            self.compare(pair, bytes([2, 0, 0]), bytes(10), 6, False)

    def test_u32_high_bit_and_preceding_failure(self):
        for pair in self.images(GRADE):
            for value, sample, error in (
                (0, MAX, None), (2**32-2, 1, None), (0x87654321, 2, None),
                (9, MAX, 11), (2**32-1, 2, 642), (2**32-1, 0, 641),
            ):
                initial = pack("<IQ", value, 5)
                want = error or pack("<IQ", value, value+sample)
                self.compare(pair, pack("<BQ", 3, sample), initial, want, error != 641)
