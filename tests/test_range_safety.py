"""Safety contract for optional checked-word range propagation.

Keep the first observable failure and its rollback. A successful guard
is local to its path. Sharing a pure calculation may never equate two
reads through mutable storage, or extend a temporary's stack lifetime.
"""
from importlib.util import find_spec
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from test_compact_families import LiteSVM, execute, word
from tools.check_bundle import check_bundle


SEQUENCE = """program sequence
checked integers
input tag:u8 index:u8 amount:u8
account state signer mut owned prefix counter:u64
require index < 3 else 78
let offset:u64 = u64(index) * 8
let units:u64 = u64(amount) * 17
zero_tail(state)
store64(tail(state), offset, units)
let next:u64 = u64(index) * 8 + 8
store64(tail(state), next, units + 1)
accept
"""


MAX = 2**64 - 1


class RangeIsolation(unittest.TestCase):
    @unittest.skipUnless(find_spec("z3"), "z3 required for linked write frames")
    def test_final_image_keeps_all_three_write_frames(self):
        routes = [(5, SEQUENCE)]
        options = dict(compact_math=True, register_alloc=True, typed_ranges=True)
        report = check_bundle(routes, bundle(routes, **options), **options)
        sites = report["handlers"][0]["sites"]
        self.assertEqual([(site["kind"], site["account"], site["header"]) for site in sites],
                         [("clear", "state", 8), ("word", "state", 8), ("word", "state", 8)])

    def test_legacy_layout_keeps_its_own_branch_facts(self):
        source = """program legacy
input x:u64
account state signer mut owned out:u64
if x == 0
    state.out = 1
else
    state.out = 2
end
accept
"""
        for text in (source, source.replace("else\n    state.out = 2\n", "")):
            blob = ir.encode(text)
            self.assertEqual(compile_program(blob), compile_program(blob, typed_ranges=True))


@unittest.skipIf(LiteSVM is None, "solders required")
class RangeSafety(unittest.TestCase):
    def compare(self, source, cases):
        # Check both three-way guards and direct predicates. In each pair
        # only the range policy changes. CU need not be identical.
        for compact in (False, True):
            blob = ir.encode_typed(source, compact_predicates=compact)[0]
            images = [compile_program(blob, compact_math=compact, register_alloc=compact,
                                      typed_ranges=on)[0] for on in (False, True)]
            for data, initial, expected in cases:
                with self.subTest(data=data, initial=initial, compact=compact):
                    before, after = [execute(image, data, initial)[0] for image in images]
                    self.assertEqual(before, after)
                    status, state = after[:2]
                    if isinstance(expected, int):
                        self.assertIn(f"Custom({expected})", status)
                        self.assertEqual(state, initial)
                    else:
                        self.assertIsNone(status)
                        self.assertEqual(state, expected)

    def test_branch_exit_and_zero_trip(self):
        source = """program scopes
checked integers
input x:u64 side:u8 count:u8
account state signer mut owned mark:u64 result:u64
if side == 1
    require x < 8 else 71
    state.mark = x + 1
else
    state.mark = 8
end
let n:u64 = u64(count)
for i in 0..n limit 2
    require x < 16 else 72
    state.mark = state.mark + x
done
state.result = x + 1
accept
"""
        initial = bytes([33])*16
        self.compare(source, [
            (pack("<QBB", x, side, n), initial, result)
            for x, side, n, result in (
                (7, 1, 2, pack("<QQ", 22, 8)), (15, 0, 1, pack("<QQ", 23, 16)),
                (MAX, 1, 0, 71), (MAX, 0, 1, 72), (MAX, 0, 0, 11),
                (MAX-1, 0, 0, pack("<QQ", 8, MAX)),
            )
        ])

    def test_only_share_immutable_values_across_updates(self):
        source = """program snapshots
checked integers
input x:u8 newer:u64
account state signer mut owned amount:u64 old:u64 fresh:u64
let fee:u64 = u64(x) * 17
let prior:u64 = state.amount + fee
state.amount = newer
let charge:u64 = u64(x) * 17
let current:u64 = state.amount + charge
state.old = prior
state.fresh = current
accept
"""
        # A repeated pure fee can be shared across the intervening write.
        _, assembly = compile_program(ir.encode(source), typed_ranges=True)
        self.assertLessEqual(assembly.count(" *= "), 1)
        self.compare(source, [
            (pack("<BQ", 255, 31), pack("<3Q", 8, 0, 0), pack("<3Q", 31, 4343, 4366)),
            (pack("<BQ", 1, MAX), bytes(24), 11),
            (pack("<BQ", 0, MAX), bytes(24), pack("<3Q", MAX, 0, MAX)),
        ])

    def test_stack_slot_reuse_cannot_extend_a_cached_value(self):
        # Force enough independent temporaries to enable local slot reuse.
        # A cache keyed only by the old local name would now read another value.
        source = """program scratch
checked integers
input x:u8
account state signer mut owned first:u64 second:u64
state.first = u64(x) * 17
"""
        source += "".join(f"let tmp{i}:u64 = u64(x) + {i}\n" for i in range(260))
        source += "state.second = u64(x) * 17\naccept\n"
        self.compare(source, [(bytes([5]), bytes(16), pack("<QQ", 85, 85))])

    def test_mutable_loop_variable_is_not_a_snapshot(self):
        source = """program accumulate
checked integers
input start:u64
account state signer mut owned sum:u64
var next:u64 = start
for i in 0..3
    require next < 8 else 73
    let first:u64 = next + 1
    next = next + 1
    let second:u64 = next + 1
    state.sum = state.sum + first + second
done
accept
"""
        self.compare(source, [
            (pack("<Q", 5), bytes(8), pack("<Q", 45)),
            (pack("<Q", 6), bytes(8), 73),
            (pack("<Q", MAX), bytes(8), 73),
        ])

    def test_clearing_then_failing_the_second_store_rolls_back_both_writes(self):
        initial = bytes([41])*32
        self.compare(SEQUENCE, [
            (bytes([5, 0, 11]), initial, initial[:8] + pack("<3Q", 187, 188, 0)),
            (bytes([5, 1, 11]), initial, initial[:8] + pack("<3Q", 0, 187, 188)),
            (bytes([5, 2, 11]), initial, 13),
            (bytes([5, 3, 11]), initial, 78),
        ])

    def test_dynamic_tail_reads_before_and_after_writes(self):
        source = """program updates
checked integers
input offset:u64 value:u64
account state signer mut owned prefix old:u64 fresh:u64
state.old = load64(state, offset + 16) + 1
store64(tail(state), offset, value)
state.fresh = load64(state, offset + 16) + 1
accept
"""
        initial = pack("<4Q", 85, 12, 3, 44)
        self.compare(source, [
            (pack("<2Q", 0, 9), initial, pack("<4Q", 4, 10, 9, 44)),
            (pack("<2Q", 8, 5), initial, pack("<4Q", 45, 6, 3, 5)),
            (pack("<2Q", 8, MAX), initial, 11),
            (pack("<2Q", 9, 15), initial, 13),
            (pack("<2Q", MAX, 0), initial, 11),
        ])

    def test_simplifications_keep_operand_failure_order(self):
        source = """program first_error
checked integers
input x:u64 denominator:u64
account state signer mut owned result:u64
state.result = ((x + 1) * 0) + (x / denominator) * 1
require state.result < 9 else 74
accept
"""
        self.compare(source, [
            (pack("<2Q", x, d), bytes(8), result)
            for x, d, result in ((17, 2, pack("<Q", 8)), (18, 2, 74),
                                 (MAX, MAX, 11), (0, 0, 11))
        ])

    def test_signed_order_is_distinct_from_magnitude_order(self):
        source = """program signed
checked integers
input x:i64
account state signer mut owned difference:i64
require x < 1 else 76
state.difference = x - 1
accept
"""
        self.compare(source, [
            (pack("<q", x), bytes(8), result)
            for x, result in ((-2**63, 11), (-2**63+1, pack("<q", -2**63)),
                              (0, pack("<q", -1)), (1, 76))
        ])

    def test_high_limb_guard_does_not_constrain_low_limb(self):
        source = """program limbs
checked integers
input x:u128
account state signer mut owned low:u64
require x < 18446744073709551618 else 75
state.low = u64(x % 18446744073709551616) + 1
accept
"""
        self.compare(source, [
            (word(x), bytes(8), result)
            for x, result in ((MAX-1, pack("<Q", MAX)), (MAX, 11),
                              (MAX+2, pack("<Q", 2)), (MAX+3, 75))
        ])
