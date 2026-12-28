"""Checked subtraction after renaming operands into shared native functions."""
from struct import pack
import unittest

import test_field_flow as flow


SHARE = """program share
checked integers
input qty:u64 allow:u8
account stock signer mut owned available:u64 sent:u64
native fn left(a:u64,b:u64) -> u64 = a - b
native fn forward(t:u64,s:u64) -> u64 = left(s,t)
require qty <= stock.available else 901
stock.sent = qty
stock.available = forward(qty,stock.available)
require allow == 1 else 902
accept
"""
GAP = """program gap
checked integers
input mode:u8 before:u64 after:u64
account meter signer mut owned value:u64
native fn delta(endtime:u64,start:u64) -> u64 = endtime - start
if mode == 1
    require after >= before else 511
else
    require before <= after else 512
end
meter.value = delta(after,before)
accept
"""


@unittest.skipIf(flow.LiteSVM is None, "solders required")
class NativeOrders(unittest.TestCase):
    replay = flow.FieldFlow.replay

    def test_guard_survives_unrelated_write_and_permutation(self):
        images = flow.builds(SHARE)
        for n, qty in ((0, 0), (10, 3), (flow.MAX, flow.MAX), (flow.MAX, 1)):
            initial = pack("<QQ", n, 0)
            self.replay(images, pack("<QB", qty, 1), initial, pack("<QQ", n-qty, qty), improved=True)
            self.replay(images, pack("<QB", qty, 0), initial, 902)
        self.replay(images, pack("<QB", 1, 0), bytes(16), 901)

    def test_one_unknown_or_reversed_call_keeps_checked_shared_body(self):
        for args in ("stock.sent,qty", "qty,stock.available"):
            guard = "stock.available = forward(qty,stock.available)"
            extra = f"stock.sent = left({args})"
            for order in (extra + "\n" + guard, guard + "\n" + extra):
                with self.subTest(order=order):
                    source = SHARE.replace("stock.sent = qty\n" + guard, order)
                    self.replay(flow.builds(source), pack("<QB", 3, 0), pack("<QQ", 10, 0), 11)
        changed = SHARE.replace("stock.sent = qty", "stock.available = 0")
        self.replay(flow.builds(changed), pack("<QB", 3, 0), pack("<QQ", 10, 0), 11)

    def test_every_path_must_prove_the_same_order(self):
        images = flow.builds(GAP)
        for mode in (0, 1):
            self.replay(images, pack("<BQQ", mode, 3, 10), bytes(8), pack("<Q", 7), improved=True)
            self.replay(images, pack("<BQQ", mode, 10, 3), bytes(8), 511 if mode else 512)
        unproved = GAP.replace("before <= after", "before >= after")
        self.replay(flow.builds(unproved), pack("<BQQ", 0, 10, 3), bytes(8), 11)
