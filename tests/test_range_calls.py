"""Separate native frames and reuse only dominated results of pure computations.

Source wrappers may share arithmetic and a checked native result on the
successful edge of its first evaluation. A callee starts with its own
temporaries. A branch join or a mutation can invalidate an earlier result.
"""
from struct import iter_unpack, pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.sbpf import elf
from test_compact_families import LiteSVM, execute, word


MAX = (1 << 64) - 1
INITIAL = pack("<QQ", 23, 47)


def images(source):
    blob = ir.encode(source)
    return [compile_program(blob, compact_math=True, register_alloc=True,
                            typed_ranges=enabled)[0] for enabled in (False, True)]


def slots(image):
    return iter_unpack("<BBhi", image[len(elf(b"")):])


def native_calls(image):
    return sum(op == 0x85 and regs == 0x10 for op, regs, _, _ in slots(image))


@unittest.skipIf(LiteSVM is None, "solders required")
class RangeCalls(unittest.TestCase):
    def check_pair(self, builds, message, expected, *, faster=False):
        (before, original), (after, optimized) = [execute(img, message, INITIAL) for img in builds]
        self.assertEqual(before, after)
        if isinstance(expected, int):
            self.assertIn(f"Custom({expected})", after[0])
            self.assertEqual(after[1], INITIAL)
        else:
            self.assertEqual(after[:2], (None, expected))
        if faster:
            self.assertLess(optimized, original)

    def test_callee_high_limb_does_not_inherit_entry_constants(self):
        # Two scalar bindings in the caller used to give the callee's
        # mutable high limb a false zero bound, losing the carry check.
        source = """program limbs
checked integers
input a:u128 b:u128
account state signer mut owned result:u128
native fn combine(x:u128, y:u128) -> u128 = x + y
let first:u64 = 0
let second:u64 = 0
state.result = combine(a, b)
accept
"""
        builds = images(source)
        maximum = (1 << 128) - 1
        for x, y, expected in ((MAX, 1, word(1 << 64)), (maximum - 1, 1, word(maximum)),
                               (maximum, 1, 11), (maximum, 1 << 64, 11)):
            with self.subTest(x=x, y=y):
                self.check_pair(builds, word(x) + word(y), expected)

    def test_two_wrappers_reuse_the_same_native_result_only_after_success(self):
        source = """program invoice
checked integers
input x:u64 y:u64
account state signer mut owned quote:u64 gross:u64
native fn ratio(a:u64, b:u64) -> u64 = a / b
fn price(q:u64, d:u64) -> u64 = ratio(q, d)
fn total(n:u64, f:u64) -> u64 = ratio(n, f) + 1
let p:u64 = price(x, y)
state.quote = p
require x != 7 else 723
let t:u64 = total(x, y)
state.gross = t
accept
"""
        builds = images(source)
        self.assertEqual(list(map(native_calls, builds)), [2, 1])
        self.assertLess(len(builds[1]), len(builds[0]))
        self.check_pair(builds, pack("<QQ", 10, 2), pack("<QQ", 5, 6), faster=True)
        self.check_pair(builds, pack("<QQ", 7, 0), 11)
        self.check_pair(builds, pack("<QQ", 7, 1), 723)
        self.check_pair(builds, pack("<QQ", MAX, 1), 11)

    def test_same_arguments_do_not_merge_distinct_callees(self):
        source = """program recorder
checked integers
input stop:u64 start:u64
account data signer mut owned window:u64 timeout:u64
native fn span(x:u64, y:u64) -> u64 = x - y
native fn slack(a:u64, b:u64) -> u64 = (a - b) / 2
fn duration(a:u64, b:u64) -> u64 = span(a, b)
fn bound(p:u64, q:u64) -> u64 = span(p, q) + slack(p, q)
data.window = duration(stop, start)
data.timeout = bound(stop, start)
accept
"""
        builds = images(source)
        self.assertEqual(list(map(native_calls, builds)), [3, 2])
        self.assertLess(len(builds[1]), len(builds[0]))
        self.check_pair(builds, pack("<QQ", 101, 70), pack("<QQ", 31, 46), faster=True)
        self.check_pair(builds, pack("<QQ", 5, 5), bytes(16))
        self.check_pair(builds, pack("<QQ", 6, 7), 11)
        self.check_pair(builds, pack("<QQ", MAX, 0), 11)

    def test_different_expanded_functions_share_an_immutable_product(self):
        source = """program sensor
checked integers
input reading:u8 bias:u64
account data signer mut owned raw:u64 adjusted:u64
fn scale(x:u8) -> u64 = u64(x) * 17
fn calibrate(y:u8, z:u64) -> u64 = u64(y) * 17 + z
data.raw = scale(reading)
data.adjusted = calibrate(reading, bias)
accept
"""
        builds = images(source)
        products = [sum(op == 0x27 and imm == 17 for op, _, _, imm in slots(img)) for img in builds]
        self.assertEqual(products, [2, 1])
        self.assertLess(len(builds[1]), len(builds[0]))
        self.check_pair(builds, pack("<BQ", 255, 8), pack("<QQ", 4335, 4343), faster=True)
        self.check_pair(builds, pack("<BQ", 0, MAX), pack("<QQ", 0, MAX))
        self.check_pair(builds, pack("<BQ", 1, MAX), 11)

    def test_new_argument_value_requires_another_call(self):
        source = """program snapshot
checked integers
input amount:u64 d:u64
account state signer mut owned a:u64 b:u64
native fn ratio(x:u64, y:u64) -> u64 = x / y
var current:u64 = d
state.a = ratio(amount, current)
current = current - 1
state.b = ratio(amount, current)
accept
"""
        builds = images(source)
        self.check_pair(builds, pack("<QQ", 20, 5), pack("<QQ", 4, 5))
        self.check_pair(builds, pack("<QQ", 20, 1), 11)

    def test_skipped_call_cannot_define_a_result_at_the_join(self):
        source = """program selector
checked integers
input flag:u8 amount:u64 d:u64
account state signer mut owned a:u64 b:u64
native fn ratio(x:u64, y:u64) -> u64 = x / y
if flag == 1
    state.a = ratio(amount, d)
end
state.b = ratio(amount, d)
accept
"""
        builds = images(source)
        self.check_pair(builds, pack("<BQQ", 0, 12, 2), pack("<QQ", 23, 6))
        self.check_pair(builds, pack("<BQQ", 1, 12, 2), pack("<QQ", 6, 6))
        self.check_pair(builds, pack("<BQQ", 0, 12, 0), 11)
