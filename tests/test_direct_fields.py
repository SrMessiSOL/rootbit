"""Test direct writes against independent packed layouts and the linked machine code."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb.checks.check_bundle import check_bundle
from rb.checks.check_fields import prove_cover
from rb.dispatch import bundle
from test_compact_families import LiteSVM, execute, word


FIELDS = """program certificate
checked integers
input tag:u8 count:u64
account record_data signer mut owned pad:u8 low:u16 mid:u32 high:u64 total:u128 last:pubkey
record_data.low = u16(count)
record_data.mid = u32(count)
record_data.high = count
record_data.total = u128(count)
record_data.last = record_data.key
accept
"""
TALLY = """program votes
checked integers
input tag:u8 n:u64
account vote signer mut owned pad:u8 tally:u128 status:u8 rest:u64
vote.tally = vote.tally + u128(n)
vote.status = tag
require n <= 9 else 81
accept
"""


def review(text, alloc=True):
    routes = [(1, text)]
    options = dict(decode_first=True, typed_ranges=True, register_alloc=alloc)
    image = bundle(routes, **options)

    def inspect(data):
        report = check_bundle(routes, data, direct_fields=True, **options)
        return report["handlers"][0]["direct_fields"]
    return image, inspect


@unittest.skipUnless(find_spec("z3"), "requires Z3")
class DirectFields(unittest.TestCase):
    def test_complete_little_endian_frame_with_spilled_role(self):
        for alloc in (False, True):
            for extra in ("", "account a\naccount b\naccount c\naccount d\n"):
                image, inspect = review(FIELDS.replace("account record_data", extra+"account record_data"), alloc)
                fields = inspect(image)
                self.assertEqual([(f["field"], f["offset"], f["width"], len(f["pcs"])) for f in fields],
                                 [("low", 1, 2, 2), ("mid", 3, 4, 4), ("high", 7, 8, 1),
                                  ("total", 15, 16, 2), ("last", 31, 32, 4)])
                for f in fields:
                    pc = f["pcs"][-1]
                    for byte in (1, 2):
                        changed = bytearray(image)
                        changed[120+pc*8+byte] ^= 1
                        with self.assertRaisesRegex(ValueError, "unexpected fixed store"):
                            inspect(bytes(changed))

    def test_signed_and_extended_words(self):
        for t in ("i8", "i16", "i32", "i64", "i128", "i256", "u256"):
            text = f"""program price
checked integers
input tag:u8 change:{t}
account price mut owned prefix flags:u8 quote:{t}
price.quote = change
accept
"""
            image, inspect = review(text)
            field, = inspect(image)
            self.assertEqual((field["kind"], field["width"], field["offset"]), (t, int(t[1:])//8, 1))

    def test_incomplete_shifted_or_overlapping_store_ranges(self):
        prove_cover(24, 1, 16, ((1, 8), (9, 8)))
        for ranges in (((1, 8),), ((0, 8), (8, 8)), ((1, 8), (8, 8)), ((1, 8), (10, 8))):
            with self.assertRaises(ValueError):
                prove_cover(24, 1, 16, ranges)

    @unittest.skipIf(LiteSVM is None, "requires LiteSVM")
    def test_same_image_preserves_neighbors_and_rolls_back_after_assignment(self):
        initial = b"\x92" + word(2**64-1) + b"\x19" + word(53, 64)
        for alloc in (False, True):
            image, inspect = review(TALLY, alloc)
            self.assertEqual([f["offset"] for f in inspect(image)], [1, 17])
            (error, data, *_), cost = execute(image, pack("<BQ", 1, 9), initial)
            self.assertIsNone(error)
            self.assertEqual(data, b"\x92"+word(2**64+8)+b"\1"+initial[-8:])
            self.assertGreater(cost, 0)
            (error, data, *_), _ = execute(image, pack("<BQ", 1, 10), initial)
            self.assertIn("81", error)
            self.assertEqual(data, initial)
