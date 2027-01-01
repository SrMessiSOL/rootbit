"""RB 7.0 marks runtime suffix writes independently of fixed stores and zeroing."""

from hashlib import sha256
import unittest
from unittest.mock import patch

from rb import ir
from rb.language import Program


def physical(target, *, checked=True):
    """Exercise the binary layer independently of the source checker."""
    marker = "let __rbi_marker = 0\n" if checked else ""
    text = (
        "program journal\naccount row mut owned prefix tail:opaque8\n"
        + marker + target + " = 17\naccept\n"
    )
    with patch("rb.numeric.lower", return_value=(text, {} if checked else None)):
        return ir.encode("placeholder")


def flags(blob, value):
    return blob[:4] + bytes([value]) + blob[5:]


class TailIR(unittest.TestCase):
    def test_source_selects_only_the_emitted_effects(self):
        header = """program readings
checked integers
record Reading value:u64 status:u16
input idx:u64
account page mut owned prefix count:u32
"""
        cases = (
            ("view item = tail(page)[idx] as Reading\nrequire item.value > 0\nendview", 0),
            ("view mut item = tail(page)[idx] as Reading\nrequire item.status == 0\nendview", 0),
            ("view mut item = tail(page)[idx] as Reading\nitem.status = 4\nendview", ir.TAIL_STORE),
            ("store64(tail(page), idx, 7)", ir.TAIL_STORE),
            ("zero_tail(page)\nstore64(tail(page), idx, 8)", ir.ZERO_TAIL | ir.TAIL_STORE),
        )
        for body, effects in cases:
            with self.subTest(body=body):
                raw = ir.encode(header + body + "\naccept\n")
                self.assertEqual(raw[4], ir.CHECKED | effects)
                self.assertEqual(any(map(ir.is_tail_store, ir.decode(raw))), bool(effects & ir.TAIL_STORE))

    def test_physical_destination(self):
        for target in ("__rbi_store64(tail(row), 0)", "(__rbi_store64)((tail((row))), 8 + 1)",
                       "((__rbi_store64((tail)(row), 0)))"):
            with self.subTest(target=target):
                blob = physical(target)
                self.assertEqual(blob[:5], ir.EXTENDED + b"\x03")
                self.assertEqual(sum(ir.is_tail_store(row) for _, row in Program(blob).body), 1)
                with self.assertRaisesRegex(ValueError, "inconsistent tail store capability"):
                    ir.decode(flags(blob, ir.CHECKED))
        with self.assertRaisesRegex(ValueError, "checked integers"):
            physical("__rbi_store64(tail(row), 0)", checked=False)

    def test_capability_in_both_directions(self):
        raw = physical("__rbi_store64(tail(row), 0)")
        fixed = physical("__rbi_store64(row.tail, 0)")
        self.assertEqual(ir.TAIL_STORE, 2)
        for bad in (
            flags(raw, ir.CHECKED),
            flags(raw, ir.TAIL_STORE),
            flags(raw, 0),
            ir.MAGIC + raw[5:],
            flags(fixed, ir.CHECKED | ir.TAIL_STORE),
            flags(raw, ir.CHECKED | ir.ZERO_TAIL),
        ):
            with self.subTest(header=bad[:5]), self.assertRaises(ValueError):
                ir.decode(bad)

    def test_bad_operands(self):
        for target in ("__rbi_store64(tail(), 0)", "__rbi_store64(tail(row.tail), 0)",
                       "__rbi_store64(tail(row, row), 0)", "__rbi_store64(tail(row))"):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "tail store operands"):
                physical(target)
        # The second write must still be validated after seeing one correct store.
        raw = physical("__rbi_store64(tail(row), 0) = 1\n__rbi_store64(tail(other), 8)")
        self.assertIn(b"\x05\x00other", raw)
        damaged = raw.replace(b"\x05\x00other", b"\x05\x0012345")
        with self.assertRaisesRegex(ValueError, "tail store operands"):
            ir.decode(damaged)

    def test_suffix_writes_are_modeled_before_contracts(self):
        from rb.compiler import Compiler
        from rb.verify import paths, solve
        from rb.bounded_paths import ZERO, read_bytes

        program = Program(physical("__rbi_store64(tail(row), 0)"))
        state, = paths(program)
        value = read_bytes(state.memory["row"],ZERO,8)
        self.assertIsNotNone(solve(state))
        self.assertIsNone(solve(state,value==17))
        self.assertIsNotNone(solve(state,value==18))
        self.assertIsNone(solve(state,state.env["row.size"]>=16))
        with self.assertRaisesRegex(ValueError, "verification needs a contract"):
            Compiler(program).build(verify_all=True)

    def test_previous_bytes(self):
        # SHA-256 values from the earlier 7.0 writer at cf1d43a.
        controls = (
            ("program fixed\nchecked integers\naccount log mut owned prefix tail:opaque8\n"
             "store64(log.tail, 0, 7)\naccept\n",
             "38310d73046bc7977388333139bbc8bbf7c8f9a80ea3db5d80090f668502f269"),
            ("program tail_field\nchecked integers\naccount tail mut owned grow region:opaque9\n"
             "store64(tail.region, 1, 42)\naccept\n",
             "61932300c004d9642c459a94066f39b90d1ae39788cdc413e2571ddbf1469c67"),
            ("program clear\nchecked integers\naccount log mut owned prefix header:u64\n"
             "zero_tail(log)\naccept\n",
             "39d4367e26d2012bcbf2977fee5cac1970e92e62c772f94c42319fccc7ec5e5b"),
        )
        for source, expected in controls:
            with self.subTest(source=source):
                raw = ir.encode(source)
                self.assertEqual(sha256(raw).hexdigest(), expected)
                self.assertFalse(raw[4] & ir.TAIL_STORE)
                self.assertFalse(any(map(ir.is_tail_store, ir.decode(raw))))
