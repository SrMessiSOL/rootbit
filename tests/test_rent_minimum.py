"""Dynamic rent independent of System CPI, including checked operands and branch order."""
from struct import pack
import unittest

from rb import ir
from test_field_flow import MAX, LiteSVM, builds, execute


QUOTE = """program quote
checked integers
input space:u64 extra:u64
account state signer mut owned amount:u64
require extra > 0 else 715
let charge:u64 = rent_minimum(space)
state.amount = charge + extra
accept
"""


class RentMinimum(unittest.TestCase):
    def test_only_entry_u64(self):
        for expr in ("rent_minimum()", "rent_minimum(space, extra)", "rent_minimum(u8(space))",
                     "rent_minimum(span=space)"):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                ir.encode(QUOTE.replace("rent_minimum(space)", expr))
        with self.assertRaises(ValueError):
            ir.encode(QUOTE.replace("require extra", "fn fee(n:u64) -> u64 = rent_minimum(n)\nrequire extra")
                      .replace("rent_minimum(space)", "fee(space)"))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_local_declarations_keep_their_meaning(self):
        for modifier in ("", "native "):
            fn = modifier + "fn rent_minimum(k:u64) -> u64 = k + 1"
            source = QUOTE.replace("require extra", fn + "\nrequire extra")
            for image in builds(source):
                self.assertEqual(execute(image, pack("<QQ", 7, 1), bytes(8))[0][:2], (None, pack("<Q", 9)))
        record = (QUOTE.replace("input space", "struct rent_minimum value:u64\ninput space")
                  .replace("charge:u64", "charge:rent_minimum").replace("charge +", "charge.value +"))
        for image in builds(record):
            self.assertEqual(execute(image, pack("<QQ", 7, 1), bytes(8))[0][:2], (None, pack("<Q", 8)))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_input_after_syscall_and_checked_boundaries(self):
        initial = pack("<Q", 21)
        rate = LiteSVM().minimum_balance_for_rent_exemption(0) // 128
        last = MAX // rate - 128
        for image in builds(QUOTE):
            for space in (0, 1, 10240, last):
                charge = (space + 128) * rate
                (err, state, _, _), _ = execute(image, pack("<QQ", space, 1), initial)
                self.assertEqual((err, state), (None, pack("<Q", charge + 1)))
            for space, extra, reason in ((MAX, 0, "Custom(715)"), (MAX, 1, "ArithmeticOverflow"),
                                         (last + 1, 1, "ArithmeticOverflow"), (0, MAX, "Custom(11)")):
                (err, state, _, _), _ = execute(image, pack("<QQ", space, extra), initial)
                self.assertIn(reason, err)
                self.assertEqual(state, initial)
