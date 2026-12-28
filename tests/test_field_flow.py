"""Field bounds at shared native call sites and structured control-flow joins."""
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from test_compact_families import execute, LiteSVM


CALIBRATION = """program calibration
checked integers
input replacement:u64 allow:u8
account meter signer mut owned reading:u8 offset:u64 first:u64 second:u64
native fn scaled(x:u64) -> u64 = x * 37 + 4
require meter.offset <= 255 else 7201
let saved:u64 = meter.offset
meter.offset = replacement
meter.first = scaled(u64(meter.reading))
meter.second = scaled(saved)
require saved <= 255 else 7202
require allow == 1 else 7203
accept
"""
SHIPPING = """program shipping
checked integers
input qty:u64 now:u8 allow:u8
account stock signer mut owned available:u64 sent:u64 queued:u64
require qty <= stock.available else 7301
if now == 1
    stock.sent = qty
else
    stock.queued = qty
end
stock.available = stock.available - qty
require allow == 1 else 7302
accept
"""
STEPS = """program calibration_steps
checked integers
input mode:u8
account meter signer mut owned units:u64 weight:u64 offset:u64
if mode == 1
    require meter.units <= 10 else 7401
else
    require meter.units <= 20 else 7402
end
meter.weight = meter.units * 37
meter.offset = meter.units + 18446744073709551600
accept
"""
OPTS = dict(compact_math=True, register_alloc=True, typed_ranges=True, private_spills=True)
MAX = 2**64 - 1


def builds(source):
    blob = ir.encode(source)
    return (compile_program(blob, optimize=False)[0], compile_program(blob, **OPTS)[0],
            compile_program(blob, field_ranges=True, **OPTS)[0])


@unittest.skipIf(LiteSVM is None, "solders required")
class FieldFlow(unittest.TestCase):
    def replay(self, images, message, initial, expected, *, improved=False):
        plain, control, candidate = [execute(img, message, initial) for img in images]
        self.assertEqual(plain[0], control[0])
        self.assertEqual(control[0], candidate[0])
        self.assertLessEqual(candidate[1], control[1])
        if isinstance(expected, int):
            self.assertIn(f"Custom({expected})", candidate[0][0])
            self.assertEqual(candidate[0][1], initial)
        else:
            self.assertEqual(candidate[0][:2], (None, expected))
        if improved:
            self.assertLess(len(images[2]), len(images[1]))
            self.assertLess(candidate[1], control[1])

    def test_direct_and_captured_fields_reach_one_native_function(self):
        images = builds(CALIBRATION)
        asm = compile_program(ir.encode(CALIBRATION), field_ranges=True, **OPTS)[1]
        for code in (7201, 7202, 7203):
            self.assertIn(f"goto error_{code}\n", asm)
        for reading, saved in ((0, 255), (255, 0), (255, 255)):
            before = pack("<BQQQ", reading, saved, 22, 23)
            after = pack("<BQQQ", reading, MAX, reading * 37 + 4, saved * 37 + 4)
            self.replay(images, pack("<QB", MAX, 1), before, after, improved=True)
            self.replay(images, pack("<QB", MAX, 0), before, 7203)
        self.replay(images, pack("<QB", MAX, 0), pack("<BQQQ", 0, 256, 22, 23), 7201)

    def test_unbounded_site_in_either_order_preserves_checked_native_body(self):
        # A parameter may shadow an unrelated capture in the caller.
        program = CALIBRATION.replace("scaled(x:u64) -> u64 = x *", "scaled(saved:u64) -> u64 = saved *")
        for site in ("u64(meter.reading)", "saved"):
            with self.subTest(site=site):
                # The field was overwritten after capturing the original value.
                source = program.replace(f"scaled({site})", "scaled(meter.offset)")
                images = builds(source)
                before = pack("<BQQQ", 5, 8, 22, 23)
                self.replay(images, pack("<QB", MAX, 0), before, 11)
                self.replay(images, pack("<QB", 2, 0), before, 7203)
                a, b = (2, 8) if site == "u64(meter.reading)" else (5, 2)
                self.replay(images, pack("<QB", 2, 1), before,
                            pack("<BQQQ", 5, 2, a * 37 + 4, b * 37 + 4))

    def test_native_result_bounds_are_conditional_on_success(self):
        # The quotient is bounded on success even if its numerator can fail.
        images = builds("""program pairs
checked integers
input next:u64
account state signer mut owned amount:u64 pairs:u64
native fn count(x:u64) -> u64 = (x + 1) / 2
state.amount = next
let n:u64 = count(state.amount)
state.pairs = n * 2
accept
""")
        before = pack("<QQ", 5, 1)
        for qty in (0, 1, MAX-1):
            self.replay(images, pack("<Q", qty), before, pack("<QQ", qty, qty + qty % 2))
        self.replay(images, pack("<Q", MAX), before, 11)

    def test_disjoint_branch_writes_preserve_capacity(self):
        images = builds(SHIPPING)
        for now in (0, 1):
            for qty in (0, 55, MAX):
                before = pack("<QQQ", MAX, 17, 29)
                after = pack("<QQQ", MAX - qty, qty if now else 17, 29 if now else qty)
                self.replay(images, pack("<QBB", qty, now, 1), before, after, improved=True)
            self.replay(images, pack("<QBB", 4, now, 0), pack("<QQQ", 3, 17, 29), 7301)
            self.replay(images, pack("<QBB", 4, now, 0), pack("<QQQ", 4, 17, 29), 7302)

    def test_one_branch_write_invalidates_capacity_in_either_order(self):
        for now, member in ((1, "sent"), (0, "queued")):
            with self.subTest(now=now):
                source = SHIPPING.replace(f"stock.{member} = qty", "stock.available = 0")
                images = builds(source)
                before = pack("<QQQ", 7, 17, 29)
                self.replay(images, pack("<QBB", 4, now, 0), before, 11)
                self.replay(images, pack("<QBB", 4, 1-now, 0), before, 7302)

    def test_same_spelling_in_both_arms_does_not_authorize_an_outer_binding(self):
        images = builds("""program names
checked integers
input qty:u64 now:u8
account stock signer mut owned available:u64 sent:u64 queued:u64
if now == 1
    let n:u64 = stock.sent
    require n <= stock.available else 7501
else
    let n:u64 = stock.queued
    require n <= stock.available else 7502
end
let n:u64 = qty
stock.available = stock.available - n
accept
""")
        for now in (0, 1):
            before = pack("<QQQ", 7, 3, 5)
            self.replay(images, pack("<QB", 8, now), before, 11)
            self.replay(images, pack("<QB", 7, now), before, pack("<QQQ", 0, 3, 5))

    def test_join_bounds_cover_both_successful_arms(self):
        # Both bounds prove multiplication safe. Only the first bound would
        # permit an unchecked addition of MAX - 15.
        images = builds(STEPS)
        for mode, units in ((1, 10), (0, 15)):
            self.replay(images, pack("<B", mode), pack("<QQQ", units, 1, 2),
                        pack("<QQQ", units, units * 37, units + MAX - 15), improved=True)
        for mode, units, error in ((1, 11, 7401), (0, 16, 11), (0, 20, 11), (0, 21, 7402)):
            self.replay(images, pack("<B", mode), pack("<QQQ", units, 1, 2), error)
