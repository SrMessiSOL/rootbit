"""Prove a checked word subset of native u128 and i128 without changing the ABI."""
from struct import iter_unpack, pack
import unittest

from rb import ir
from rb.compiler import Compiler, compile_program
from rb.language import Program
from rb.sbpf import elf
from test_compact_families import LiteSVM, execute, word


MAX = (1 << 64) - 1
INVENTORY = """program inventory
checked integers
input qty:u64 scale:u8
account state signer mut owned total:u128
native fn units(x:u128, y:u128) -> u128 = x * y + 2
require qty <= 1000000 else 707
state.total = units(u128(qty), u128(scale))
accept
"""

DURATION = """program duration
checked integers
input end_slot:u64 timeout:u8
account state signer mut owned expiry:i128
native fn scaled(x:i128, y:i128) -> i128 = (x + y) / 10
require end_slot <= 9000000000 else 882
state.expiry = scaled(i128(end_slot), i128(timeout))
require timeout != 3 else 883
accept
"""

MIXED = """program markers
checked integers
input delta:u8 clock:u128
account state signer mut owned short:u128 wide:u128
native fn next_tick(x:u128) -> u128 = x + 1
state.short = next_tick(u128(delta))
state.wide = next_tick(clock)
accept
"""

BOUNDED = """program step
checked integers
input n:u128
account data signer mut owned amount:u128
native fn step(x:u128) -> u128 = x * 3
require n <= 100000 else 77
data.amount = step(n)
accept
"""

SIGNED = """program signed_ratio
checked integers
input a:i128 b:i128
account state signer mut owned result:i128
native fn divide(x:i128, y:i128) -> i128 = x / y
state.result = divide(a,b)
accept
"""

MUTABLE = """program snapshot
checked integers
input x:u64
account state signer mut owned a:u128 b:u128
native fn triple(x:u128) -> u128 = x * 3
var marker:u128 = 1
state.a = triple(marker)
marker = u128(x)
state.b = triple(marker)
accept
"""

UNUSED = """program keep
checked integers
input n:u64 d:u64
account state signer mut owned val:u128
native fn retain(x:u128, y:u128) -> u128 = x
state.val = 42
state.val = retain(u128(n), u128(n / d))
require n != 5 else 901
accept
"""


def build(source, enabled):
    c = Compiler(Program(ir.encode(source)), True)
    c.typed_ranges = enabled
    c.compact_math = c.register_alloc = True
    image, _ = c.build()
    return c, image


class NarrowingPolicy(unittest.TestCase):
    def test_default_build_and_disabled_optimizer_stay_unchanged(self):
        for source in (INVENTORY, DURATION):
            blob = ir.encode(source)
            self.assertEqual(compile_program(blob), compile_program(blob, typed_ranges=False))
            self.assertEqual(compile_program(blob, False), compile_program(blob, False, typed_ranges=True))

    def test_call_status_is_local_to_each_site_in_both_orders(self):
        short, wide = MIXED.splitlines()[-3:-1]
        for order in ((short, wide), (wide, short)):
            source = MIXED.replace(short + "\n" + wide, "\n".join(order))
            c, image = build(source, True)
            name = "__rbi_wide_u128_next_tick"
            self.assertIsNone(c.wide_inputs[name])
            code = list(iter_unpack("<BBhi", image[len(elf(b"")):]))
            for pc, statement in zip(c.leaves[name], order, strict=True):
                self.assertEqual(code[pc][:2], (0x85, 0x10))
                self.assertEqual(code[pc + 1][:2] == (0x55, 0), statement == wide)


@unittest.skipIf(LiteSVM is None, "solders required")
class WideNativeReceipts(unittest.TestCase):
    def replay(self, source, cases, words=1, *, smaller=False):
        initial = word(79) * words
        _, control = build(source, False)
        c, candidate = build(source, True)
        self.assertIsNone(c.native_env)
        self.assertIsNone(c.intervals)
        if smaller:
            self.assertLess(len(candidate), len(control))
        for message, expected in cases:
            with self.subTest(message=message.hex()):
                before, after = [execute(img, message, initial) for img in (control, candidate)]
                self.assertEqual(before[0], after[0])
                if isinstance(expected, int):
                    self.assertIn(f"Custom({expected})", after[0][0])
                    self.assertEqual(after[0][1], initial)
                else:
                    self.assertEqual(after[0][:2], (None, expected))
                    if smaller:
                        self.assertLess(after[1], before[1])
        return c

    def test_checked_product_and_independent_signed_division(self):
        raw = pack("<QB", 123, 12)
        c = self.replay(INVENTORY, [
            (raw, word(1478)), (pack("<QB", 1000000, 255), word(255000002)),
            (pack("<QB", 1000001, 1), 707)], smaller=True)
        self.assertEqual(c.wide_inputs["__rbi_wide_u128_units"], ((0, 1000000), (0, 255)))
        self.assertEqual(len(c.leaves["__rbi_wide_u128_units"]), 1)
        self.replay(DURATION, [
            (raw, word(13)), (pack("<QB", 0, 3), 883), (pack("<QB", 9000000001, 3), 882),
            (pack("<QB", 9000000000, 255), word(900000025))], smaller=True)

    def test_refined_two_word_input_and_high_limb_rejection(self):
        self.replay(BOUNDED, [(word(100000), word(300000)), (word(1 << 64), 77)], smaller=True)

    def test_propagate_only_a_proven_nested_argument(self):
        source = INVENTORY.replace("require qty",
            "native fn bump(x:u128, y:u128) -> u128 = units(x + 1, y) + 1\nrequire qty")
        source = source.replace("= units(u128", "= bump(u128")
        c = self.replay(source, [(pack("<QB", 123, 12), word(1491)),
                                 (pack("<QB", 1000001, 255), 707)], smaller=True)
        self.assertEqual(c.wide_inputs["__rbi_wide_u128_units"], ((1, 1000001), (0, 255)))

    def test_unbounded_nested_site_widens_the_shared_body(self):
        source = MIXED.replace("state.short =",
            "native fn advance(x:u128) -> u128 = next_tick(x) + 1\nstate.short =")
        source = source.replace("next_tick(clock)", "advance(clock)")
        c = self.replay(source, [
            (b"\xff" + word(MAX), word(256) + word(MAX + 2)),
            (b"\x00" + word((1 << 128) - 1), 11),
            (b"\x00" + word((1 << 128) - 2), 11)], words=2)
        self.assertIsNone(c.wide_inputs["__rbi_wide_u128_next_tick"])

    def test_mutable_argument_and_ignored_trap(self):
        c = self.replay(MUTABLE, [(pack("<Q", MAX), word(3) + word(3 * MAX))], words=2)
        self.assertIsNone(c.wide_inputs["__rbi_wide_u128_triple"])
        self.replay(UNUSED, [(pack("<QQ", 5, 0), 11), (pack("<QQ", 5, 1), 901),
                             (pack("<QQ", 7, 2), word(7))])

    def test_signed_minimum_and_negative_remainder(self):
        minimum = -(1 << 127)
        for operation, result in (("/", -3), ("%", -2)):
            source = SIGNED.replace("x / y", f"x {operation} y")
            self.replay(source, [(word(minimum) + word(-1), 11), (word(13) + word(0), 11),
                                 (word(-17) + word(5), word(result))])

    def test_positive_arguments_can_produce_a_negative_signed_result(self):
        source = DURATION.replace("(x + y) / 10", "x - y")
        self.replay(source, [(pack("<QB", 1, 255), word(-254)),
                             (pack("<QB", 13, 2), word(11))])

    def test_small_result_does_not_bound_a_large_intermediate(self):
        source = INVENTORY.replace("x * y + 2", "(x * y) / y")
        source = source.replace("require qty <= 1000000 else 707", "require scale > 0 else 707")
        self.replay(source, [(pack("<QB", MAX, 255), word(MAX)), (pack("<QB", MAX, 0), 707)])
