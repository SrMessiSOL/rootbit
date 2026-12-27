"""Compare checked wide arithmetic with Python integers and signed VM receipts.

The product must be checked at its own width before dividing. The final cast
checks the *rounded* quotient. A failing guard or arithmetic operation retains
its position in source order and undoes all earlier writes.
"""
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from test_compact_families import LiteSVM, execute, word


BASE = 1 << 64
MAX = BASE - 1
FULL = BASE**2 - 1

ALLOCATION = """program allocation
checked integers
input x:u64 y:u64 z:u64 gate:u8
account receipt signer mut owned marker:u64 amount:u64
fn apportion(x:u64, y:u64, z:u64) -> u64 = {expr}
receipt.marker = 1
require gate != 1 else 7201
receipt.amount = apportion(x, y, z)
require gate != 2 else 7202
accept
"""

EXPRESSIONS = {
    "floor": "u64(u128(x) * u128(y) / u128(z))",
    "ceil": "u64((u128(x) * u128(y) + (u128(z) - 1)) / u128(z))",
    "strict": "u64((u128(x) * u128(y) - 1) / u128(z))",
}

CARTONS = """program cartons
checked integers
input cases:u64 units:u64 per_box:u64
account store signer mut owned quantity:u128 boxes:u64
let total:u128 = u128(cases) * u128(units)
store.quantity = total
store.boxes = u64(total / u128(per_box))
accept
"""

SAMPLES = """program samples
checked integers
input width:u128 height:u128 stride:u128
account grid signer mut owned count:u128 offset:u128
grid.offset = 211
let area:u128 = width * height
grid.count = area / stride
grid.offset = area % stride
accept
"""

SNAPSHOT = """program snapshot
checked integers
input first:u64 second:u64 d:u64
account store signer mut owned units:u64 total:u64
store.units = first
let old:u128 = u128(store.units) * u128(second)
store.units = store.units + 1
require store.units != 7 else 7203
store.total = u64(old / u128(d))
accept
"""


def allocation(mode, x, y, z, gate):
    if gate == 1:
        return 7201
    product = x * y
    if z == 0 or (mode == "strict" and product == 0):
        return 11
    # Derive rounding from the remainder independently of the emitted formula.
    q, r = divmod(product, z)
    if mode == "ceil" and r:
        q += 1
    if mode == "strict" and not r:
        q -= 1
    if q > MAX:
        return 11
    if gate == 2:
        return 7202
    return pack("<QQ", 1, q)


@unittest.skipIf(LiteSVM is None, "solders required")
class WideEquivalence(unittest.TestCase):
    def replay(self, source, size, vectors):
        blob = ir.encode(source)
        images = [compile_program(blob, compact_math=True, register_alloc=True,
                                  typed_ranges=enabled)[0] for enabled in (False, True)]
        initial = bytes(range(1, size + 1))
        for message, expected in vectors:
            with self.subTest(message=message.hex()):
                control, candidate = [execute(image, message, initial)[0] for image in images]
                self.assertEqual(candidate, control)
                if isinstance(expected, int):
                    self.assertIn(f"Custom({expected})", candidate[0])
                    self.assertEqual(candidate[1], initial)
                else:
                    self.assertEqual(candidate[:2], (None, expected))

    def test_apportionment_rounding_and_first_error(self):
        cases = [
            (0, 1, 1, 0), (1, 1, 1, 0), (1, 1, 2, 0),
            (9, 7, 3, 0), (9, 7, 4, 0), (MAX, MAX, MAX, 0),
            (MAX, MAX, MAX - 1, 0), (MAX, 1, 1, 0),
            (BASE // 2, 2, 2, 0), (BASE // 2, 2, 1, 0),  # Only strict fits.
            (MAX - 1, MAX - 1, MAX - 2, 0),  # Only ceil overflows.
            (0, MAX, 0, 0), (1, 1, 0, 1), (MAX, MAX, 1, 1),
            (1, 1, 0, 2), (MAX, MAX, 1, 2), (7, 3, 2, 2),
        ]
        for mode, expr in EXPRESSIONS.items():
            with self.subTest(mode=mode):
                self.replay(ALLOCATION.format(expr=expr), 16, [
                    (pack("<QQQB", *args), allocation(mode, *args)) for args in cases
                ])

    def test_adjustment_and_divisor_must_match_for_ceiling(self):
        expr = "u64((u128(x) * u128(y) + (u128(y) - 1)) / u128(z))"
        self.replay(ALLOCATION.format(expr=expr), 16, [
            (pack("<QQQB", 2, 10, 3, 0), pack("<QQ", 1, 9)),
            (pack("<QQQB", 0, MAX, 1, 0), pack("<QQ", 1, MAX - 1)),
            (pack("<QQQB", 2, 0, 3, 0), 11),
        ])

    def test_product_is_visible_before_narrowing_the_quotient(self):
        cases = []
        for x, y, z in ((0, 1, 2), (MAX, 1, 1), (1 << 32, 1 << 32, 1),
                        (1 << 32, 1 << 32, 2), (MAX, 2, 2), (MAX, MAX, MAX),
                        (MAX, MAX, MAX - 1), (MAX, MAX, 0)):
            total = x * y
            result = word(total) + pack("<Q", total // z) if z and total // z <= MAX else 11
            cases.append((pack("<QQQ", x, y, z), result))
        self.replay(CARTONS, 24, cases)

    def test_cast_before_division_still_rejects_a_wide_product(self):
        expr = "u64(u128(x) * u128(y)) / z"
        self.replay(ALLOCATION.format(expr=expr), 16, [
            (pack("<QQQB", MAX, 1, MAX, 0), pack("<QQ", 1, 1)),
            (pack("<QQQB", MAX, 2, 2, 0), 11),
            (pack("<QQQB", MAX, MAX, MAX, 2), 11),
        ])

    def test_full_width_inputs_check_product_before_division(self):
        cases = []
        for x, y, z in ((FULL, 1, 1), (FULL, 1, BASE), (FULL, 1, FULL),
                        (BASE + 1, MAX, BASE + 1), (BASE, 0, FULL),
                        (BASE, MAX, MAX), (BASE, MAX, 1), (MAX, 2, FULL),
                        (BASE, BASE, BASE), (FULL, 2, FULL), (FULL, 1, 0)):
            product = x * y
            if product > FULL or z == 0:
                result = 11
            else:
                q, r = divmod(product, z)
                result = word(q) + word(r)
            cases.append((word(x) + word(y) + word(z), result))
        self.replay(SAMPLES, 32, cases)

    def test_capture_before_assignment_and_divide_after_guard(self):
        self.replay(SNAPSHOT, 16, [
            (pack("<QQQ", 3, 7, 2), pack("<QQ", 4, 10)),
            (pack("<QQQ", MAX - 1, MAX, MAX), pack("<QQ", MAX, MAX - 1)),
            (pack("<QQQ", MAX, 1, 1), 11),
            (pack("<QQQ", 6, MAX, 0), 7203),
            (pack("<QQQ", 6, MAX, 1), 7203),
            (pack("<QQQ", 5, MAX, 0), 11),
        ])

    def test_quotient_between_checked_native_calls(self):
        source = """program increments
checked integers
input x:u64 y:u64 d:u64 bias:u128
account state signer mut owned delta:u64 result:u128
native fn step(n:u64) -> u64 = n + 1
native fn add(x:u128, y:u128) -> u128 = x + y
state.delta = step(x)
require y > 0 else 7204
let q:u64 = u64(u128(x) * u128(y) / u128(d))
state.result = add(u128(q), bias)
accept
"""
        self.replay(source, 24, [
            (pack("<QQQ", MAX - 1, 5, 5) + word(BASE), pack("<Q", MAX) + word(MAX - 1 + BASE)),
            (pack("<QQQ", 3, 4, 2) + word(5), pack("<Q", 4) + word(11)),
            (pack("<QQQ", MAX, 0, 0) + word(1), 11),
            (pack("<QQQ", 3, 0, 0) + word(1), 7204),
            (pack("<QQQ", 3, 1, 0) + word(1), 11),
            (pack("<QQQ", 3, 1, 1) + word(FULL), 11),
        ])
