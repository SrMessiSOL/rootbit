"""A checked i64 may live in one biased word inside an eligible handler.

Keep two's-complement data on the wire, signed order, and the original
first error. A failed cast or signed overflow must roll back preceding
writes even if a later conversion could represent the mathematical result.
Unsupported data flows must keep the original encoding byte for byte.
"""

from itertools import product
import operator
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from test_compact_families import LiteSVM, execute


LOW = -(1 << 63)
HIGH = (1 << 63) - 1
EDGES = (LOW, LOW + 1, -(1 << 32), -1, 0, 1, 1 << 32, HIGH - 1, HIGH)
ACCUMULATE = """program accumulator
checked integers
input offset:i64
account ledger signer mut owned balance:i64 stamp:u64
ledger.stamp = 8
var current:i64 = ledger.balance
current = current + offset
ledger.balance = current
require ledger.balance != -1 else 710
accept
"""
ELAPSED = """program elapsed
checked integers
input start:i64 stop:i64
account record signer mut owned delta:u64
record.delta = 1
record.delta = u64(stop - start)
accept
"""
ORDER = """program order
checked integers
input first:i64 second:i64
account record signer mut owned lower:i64
record.lower = first
if first {op} second
    record.lower = second
end
accept
"""
WINDOW = """program window
checked integers
input tag:u8 now:i64 allowed:u8
account record signer mut owned previous:i64 elapsed:u64
let saved:i64 = record.previous
record.previous = now
require allowed != 0 else 818
record.elapsed = u64(record.previous - saved)
accept
"""


def images(source):
    return [compile_program(ir.encode_typed(source, signed_word=enable)[0],
                            typed_ranges=True, compact_math=True, register_alloc=True)[0]
            for enable in (False, True)]


class SignedWord(unittest.TestCase):
    def test_explicit_independent_policy(self):
        default = ir.encode(ACCUMULATE)
        self.assertEqual(ir.encode_typed(ACCUMULATE, signed_word=False)[0], default)
        self.assertNotEqual(ir.encode_typed(ACCUMULATE, signed_word=True)[0], default)
        with self.assertRaisesRegex(ValueError, "signed word"):
            ir.encode_typed(ACCUMULATE, signed_word=1)
        plain = ORDER.format(op="<").replace("i64", "u64")
        for compact in (True, False):
            options = dict(compact_predicates=compact)
            self.assertEqual(ir.encode_typed(plain, **options)[0],
                             ir.encode_typed(plain, signed_word=True, **options)[0])

    def test_unsupported_entry_is_unchanged(self):
        for expr in ("stop * start", "stop / start", "stop % start", "-start",
                     "clock_unix_timestamp()", "i64(u64(stop))", "i64(i128(stop) + i128(start))"):
            text = ACCUMULATE.replace("offset:i64", "start:i64 stop:i64").replace("current + offset", expr)
            with self.subTest(expr=expr):
                self.assertEqual(ir.encode_typed(text, signed_word=True)[0], ir.encode(text))

    @unittest.skipIf(LiteSVM is None, "requires LiteSVM")
    def test_migrated_linked_scalar_cases(self):
        """Replay the 486 trials from #97 using the independent policies."""
        edges = (LOW, LOW+1, -2, -1, 0, 1, 2, HIGH-1, HIGH)
        base = dict(typed_ranges=True, register_alloc=True, compact_math=True, decode_first=True)
        profile = dict(compact_predicates=True, signed_word=True, reuse_literals=True)
        header = """program Measure
checked integers
input tag:u8 x:i64 y:i64
account state signer mut owned result:{kind}
"""
        maximum = "var z:i64 = x\nif z < y\n    z = y\nend\nstate.result = z"
        for operation, calculate, kind in (
            ("state.result = x + y", operator.add, "i64"),
            ("state.result = x - y", operator.sub, "i64"),
            ("state.result = u64(x - y)", operator.sub, "u64"),
            ("state.result = u64(x)", lambda x, y: x, "u64"),
            ("state.result = x * y", operator.mul, "i64"),
            (maximum, max, "i64"),
        ):
            routes = [(0, header.format(kind=kind) + operation + "\naccept\n")]
            control = bundle(routes, **base)
            candidate = bundle(routes, **base, **profile)
            self.assertEqual(control, bundle(routes, **base, **dict.fromkeys(profile, False)))
            self.assertLessEqual(len(candidate), len(control))
            if calculate is operator.mul:
                # Unsupported multiplication must keep the original representation.
                self.assertEqual(candidate, bundle(routes, **base, **dict(profile, signed_word=False)))
            for x, y in product(edges, repeat=2):
                value = calculate(x, y)
                # The cast cannot undo signed overflow in the inner subtraction.
                fits = (LOW if kind == "i64" else 0) <= value <= HIGH
                with self.subTest(operation=operation, x=x, y=y):
                    self.paired((control, candidate), pack("<Bqq", 0, x, y), bytes(8),
                                pack("<q", value) if fits else None, None if fits else 11,
                                compare_cost=True)

    @unittest.skipIf(LiteSVM is None, "requires LiteSVM")
    def test_first_error_and_snapshot_in_linked_handler(self):
        for compact in (False, True):
            for ranges in (False, True):
                programs = [bundle([(2, WINDOW)], decode_first=True, compact_predicates=compact,
                                   compact_math=True, register_alloc=True, typed_ranges=ranges,
                                   signed_word=enabled) for enabled in (False, True)]
                for saved, now, allowed, error in ((LOW, -1, 1, None), (LOW, HIGH, 1, 11),
                                                   (LOW, HIGH, 0, 818), (1, -1, 1, 11),
                                                   (HIGH, LOW, 0, 818), (-4, 4, 1, None)):
                    expected = pack("<qQ", now, now - saved) if error is None else None
                    with self.subTest(compact=compact, ranges=ranges, saved=saved, now=now):
                        self.paired(programs, pack("<BqB", 2, now, allowed), pack("<qQ", saved, 88),
                                    expected, error)

    def paired(self, programs, message, prior, expected, error=None, *, compare_cost=False):
        (first, old), (second, new) = (execute(program, message, prior) for program in programs)
        if compare_cost:
            self.assertLessEqual(new, old)
        self.assertEqual(first, second)
        code = (None if error is None else
                f"TransactionErrorInstructionError((0, Tagged(InstructionErrorCustom({error}))))")
        self.assertEqual(first[:2], (code, prior if error is not None else expected))

    @unittest.skipIf(LiteSVM is None, "requires LiteSVM")
    def test_checked_mutable_add_sub_and_rollback(self):
        for symbol, fn in (("+", operator.add), ("-", operator.sub)):
            programs = images(ACCUMULATE.replace(" + ", f" {symbol} "))
            self.assertLess(len(programs[1]), len(programs[0]))
            for value, offset in product(EDGES, repeat=2):
                result = fn(value, offset)
                fits = LOW <= result <= HIGH
                error = 11 if not fits else 710 if result == -1 else None
                with self.subTest(op=symbol, value=value, offset=offset):
                    self.paired(programs, pack("<q", offset), pack("<qQ", value, 5),
                                pack("<qQ", result, 8) if fits else None, error)

    @unittest.skipIf(LiteSVM is None, "requires LiteSVM")
    def test_checked_elapsed_and_cast(self):
        for expr in ("stop - start", "stop"):
            programs = images(ELAPSED.replace("stop - start", expr))
            self.assertLess(len(programs[1]), len(programs[0]))
            for start, stop in product(EDGES if expr != "stop" else (0,), EDGES):
                delta = stop - start
                fits = 0 <= delta <= HIGH
                with self.subTest(expr=expr, start=start, stop=stop):
                    self.paired(programs, pack("<qq", start, stop), pack("<Q", 88),
                                pack("<Q", delta) if fits else None, None if fits else 11)

    @unittest.skipIf(LiteSVM is None, "requires LiteSVM")
    def test_signed_order_and_wire_bytes(self):
        for symbol, fn in (("<", operator.lt), ("<=", operator.le), ("==", operator.eq),
                           ("!=", operator.ne), (">=", operator.ge), (">", operator.gt)):
            programs = images(ORDER.format(op=symbol))
            for a, b in product(EDGES, repeat=2):
                with self.subTest(op=symbol, a=a, b=b):
                    self.paired(programs, pack("<qq", a, b), pack("<q", 88),
                                pack("<q", b if fn(a, b) else a))
