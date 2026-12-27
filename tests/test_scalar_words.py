"""Differential scalar ABI and arithmetic checks with a Python integer oracle."""
import unittest
from itertools import product
from struct import pack
from rb.dispatch import bundle
from test_compact_families import execute, LiteSVM

LIMIT = 1 << 63
VALUES = (-LIMIT, -LIMIT + 1, -2, -1, 0, 1, 2, LIMIT - 2, LIMIT - 1)
HEADER = """program Measure
checked integers
input tag:u8 x:i64 y:i64
account state signer mut owned result:i64
"""
POLICY = dict(typed_ranges=True, register_alloc=True, compact_math=True, decode_first=True)


class Words(unittest.TestCase):
    @unittest.skipUnless(LiteSVM, "requires solders")
    def test_signed(self):
        for term, calc, low in [
            ("x + y", lambda x, y: x+y, -LIMIT),
            ("x - y", lambda x, y: x-y, -LIMIT),
            ("u64(x - y)", lambda x, y: x-y, 0),
            ("u64(x)", lambda x, y: x, 0),
            ("x * y", lambda x, y: x*y, -LIMIT),
            ("x", lambda x, y: x if x >= y else y, -LIMIT),
        ]:
            body = HEADER if low else HEADER.replace("result:i64", "result:u64")
            if term == "x":
                body += "var z:i64 = x\nif z < y\n    z = y\nend\nstate.result = z\n"
            else:
                body += f"state.result = {term}\n"
            routes = [(0, body+"accept\n")]
            base = bundle(routes, **POLICY)
            fast = bundle(routes, scalar_words=True, **POLICY)
            self.assertEqual(base, bundle(routes, scalar_words=False, **POLICY))
            for x, y in product(VALUES, repeat=2):
                args = pack("<Bqq", 0, x, y)
                before, _ = execute(base, args, bytes(8))
                after, _ = execute(fast, args, bytes(8))
                self.assertEqual(before[:3], after[:3], (term, x, y))
                result = calc(x, y)
                self.assertEqual(after[0] is None, low <= result < LIMIT, (term, x, y))
                if after[0] is None:
                    self.assertEqual(after[1], pack("<q", result))
