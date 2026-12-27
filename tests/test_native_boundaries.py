"""Check native call and branch boundaries against explicit transaction outcomes.

A restricted call must never narrow an unrestricted sibling. Facts at a join
must hold on every incoming path. Even a discarded argument must still fail
before a later guard, rolling back any earlier account writes.
"""
from struct import pack
import unittest
from unittest.mock import patch

from rb import ir
from rb.compiler import compile_program
from test_compact_families import LiteSVM, execute


MAX = (1 << 64) - 1
INITIAL = pack("<QQ", 43, 71)


class NativeValidation(unittest.TestCase):
    def test_inline_only_entry_still_validates_the_full_native_graph(self):
        # Exercise binary IR directly. The source analyzer also rejects
        # this ninth level, even though the entry uses only the identity.
        chain = "\n".join(f"fn __rbi_leaf_f{i}(a) = __rbi_leaf_f{i-1}(a)"
                          for i in range(1, 9))
        physical = f"""program depth
fn __rbi_leaf_f0(a) = a
{chain}
input x:u64
account state signer mut owned a:u64
let __rbi_marker = 0
let __rbi_1 = __rbi_leaf_f0(x)
state.a = __rbi_1
accept
"""
        with patch("rb.numeric.lower", return_value=(physical, {})):
            blob = ir.encode("program depth")
        for enabled in (False, True):
            with self.subTest(typed_ranges=enabled):
                with self.assertRaisesRegex(ValueError, "native depth exceeds eight"):
                    compile_program(blob, typed_ranges=enabled)


@unittest.skipIf(LiteSVM is None, "solders required")
class NativeBoundaries(unittest.TestCase):
    def replay(self, source, layout, cases):
        blob = ir.encode(source)
        images = [compile_program(blob, compact_math=True, register_alloc=True,
                                  typed_ranges=enabled)[0] for enabled in (False, True)]
        for args, expected in cases:
            with self.subTest(args=args):
                data = pack(layout, *args)
                control, candidate = [execute(image, data, INITIAL)[0] for image in images]
                self.assertEqual(control, candidate)
                if isinstance(expected, int):
                    self.assertIn(f"Custom({expected})", candidate[0])
                    self.assertEqual(candidate[1], INITIAL)
                else:
                    self.assertEqual(candidate[:2], (None, pack("<QQ", *expected)))

    def test_restricted_direct_call_and_unrestricted_nested_caller(self):
        source = """program ticks
checked integers
input small:u64 stamp:u64
account clock signer mut owned next:u64 expiry:u64
native fn step(x:u64) -> u64 = x + 1
native fn extend(y:u64) -> u64 = step(y) + 1
require small <= 9 else 721
clock.next = step(small)
clock.expiry = extend(stamp)
accept
"""
        self.replay(source, "<QQ", [
            ((9, MAX - 2), (10, MAX)),
            ((9, MAX - 1), 11),  # Overflow in the caller.
            ((9, MAX), 11),      # Overflow in the nested callee.
            ((10, MAX), 721),
        ])

    def test_shared_body_keeps_checks_for_a_wider_first_argument(self):
        source = """program counter
checked integers
input high:u64 low:u64
account meter signer mut owned total:u64 remainder:u64
native fn increment(x:u64) -> u64 = ((x + 1) * 2 + 1) / 2
require low <= 15 else 728
meter.total = increment(high)
meter.remainder = increment(low)
accept
"""
        self.replay(source, "<QQ", [
            ((MAX // 2 - 1, 15), (MAX // 2, 16)),
            ((MAX // 2, 15), 11), ((MAX, 15), 11), ((MAX, 16), 728),
        ])

    def test_every_branch_limits_the_value_but_by_different_amounts(self):
        source = """program window
checked integers
input mode:u8 length:u64
account state signer mut owned raw:u64 adjusted:u64
native fn adjust(x:u64) -> u64 = x * 3
state.raw = length
if mode == 1
    require length <= 10 else 722
else
    require length <= 20 else 723
end
require length <= 20 else 724
state.adjusted = adjust(length)
accept
"""
        self.replay(source, "<BQ", [
            ((1, 10), (10, 30)), ((1, 11), 722),
            ((0, 20), (20, 60)), ((0, 21), 723), ((0, MAX), 723),
        ])

    def test_one_branch_cannot_discharge_a_later_guard_or_overflow(self):
        source = """program ticket
checked integers
input mode:u8 serial:u64
account book signer mut owned current:u64 following:u64
native fn advance(x:u64) -> u64 = x + 1
if mode == 1
    require serial <= 10 else 725
else
    book.current = serial
end
book.following = advance(serial)
require serial <= 10 else 726
accept
"""
        self.replay(source, "<BQ", [
            ((1, 10), (43, 11)), ((0, 10), (10, 11)),
            ((1, 11), 725), ((0, 11), 726), ((0, MAX), 11),
        ])

    def test_inequality_on_only_one_path_cannot_prove_subtraction(self):
        source = """program capacity
checked integers
input mode:u8 capacity:u64 used:u64
account tank signer mut owned current:u64 available:u64
if mode == 1
    require capacity >= used else 729
else
    require capacity > 0 else 730
end
tank.current = used
tank.available = capacity - used
accept
"""
        self.replay(source, "<BQQ", [
            ((1, 7, 7), (7, 0)), ((0, MAX, 1), (1, MAX - 1)),
            ((1, 1, 2), 729), ((0, 1, 2), 11), ((0, 0, 2), 730),
        ])

    def test_mutated_argument_is_evaluated_even_if_callee_ignores_it(self):
        source = """program sample
checked integers
input reading:u64 divisor:u64
account sensor signer mut owned first:u64 last:u64
native fn keep(x:u64, y:u64) -> u64 = x
var current:u64 = 1
sensor.first = keep(reading, reading / current)
current = divisor
sensor.last = keep(reading, reading / current)
require reading != 7 else 727
accept
"""
        self.replay(source, "<QQ", [
            ((MAX, 2), (MAX, MAX)), ((7, 1), 727),
            ((7, 0), 11), ((0, 0), 11),
        ])
