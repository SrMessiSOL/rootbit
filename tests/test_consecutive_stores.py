"""Only a private byte offset survives an independently checked account write."""

from importlib.util import find_spec
import unittest

from rb.dispatch import bundle
from test_record_frames import PALETTE
from test_store_fallback import ALIGNED
from tools.check_bundle import check_bundle
from tools.check_writes import decode, entrances, store_proof


CELLS = """program cells
checked integers
record Cell stamp:u64 value:u64
input tag:u8 slot:u64 value:u64
account sheet mut owned rev:u8 cells:opaque64
view mut cell = sheet.cells[slot] as Cell
    cell.stamp = value
    cell.value = cell.stamp + 1
endview
accept
"""
COLORS = PALETTE.replace("input count", "input tag:u8 count").replace(
    "grow revision:u16", "revision:u16 colors:opaque256").replace("tail(page)", "page.colors")


def inspect(text, registers, records=True):
    entries = [(3, text)]
    options = dict(typed_ranges=True, register_alloc=registers, decode_first=True)
    base = bundle(entries, **options)
    image = bundle(entries, store_bounds=True, **options)
    report = check_bundle(entries, image, records=records, fixed_regions=True,
                          store_bounds=True, **options)
    return len(base) - len(image), decode(image), report["handlers"][0]


@unittest.skipUnless(find_spec("z3"), "requires Z3")
class ConsecutiveStores(unittest.TestCase):
    def test_later_store_depends_on_prior_frame_and_new_window(self):
        for registers in (False, True):
            saved, code, handler = inspect(CELLS, registers)
            first, last = handler["sites"]
            self.assertEqual(saved, 16)
            self.assertEqual(first["proof"]["max_offset"], 48)
            self.assertEqual(last["proof"]["max_offset"], 56)
            self.assertEqual(first["proof"]["index_guard"], last["proof"]["index_guard"])
            self.assertEqual(last["proof"]["prior_stores"], [first["pc"]])
            args = code, handler["start"], last["address_pc"], entrances(code)
            with self.assertRaisesRegex(ValueError, "interfering store"):
                store_proof(*args, 64)
            with self.assertRaisesRegex(ValueError, "unproved store offset"):
                store_proof(*args, 63, {first["pc"]})
            self.assertEqual(store_proof(*args, 64, {first["pc"]}), last["proof"])

    def test_consecutive_narrow_writes_reload_each_previous_word(self):
        for registers in (False, True):
            saved, _, handler = inspect(COLORS, registers)
            raw, *stores = handler["sites"]
            self.assertIsNotNone(raw["guard"])
            self.assertEqual(saved, 32)
            prior = []
            for member, site in zip(handler["assignments"], stores, strict=True):
                self.assertEqual(site["proof"].get("prior_stores", []), prior)
                self.assertLess(prior[-1] if prior else raw["pc"], member["read_pc"])
                self.assertLess(member["read_pc"], site["address_pc"])
                prior.append(site["pc"])

    def test_replaced_private_spill_is_not_the_checked_offset(self):
        text = ALIGNED.replace("accept", "store64(sheet.slots, cursor * 8, ink)\naccept")
        _, code, handler = inspect(text, False, records=False)
        first, last = handler["sites"]
        pc = first["pc"]
        # Identify the reload feeding the second address. Even though the
        # account write is certified, the spill must still be the same word.
        self.assertEqual(code[pc+1][:3], (0x79, 2, 10))
        slot = code[pc+1][3]
        code[pc-2] = (0x7b, 10, 3, slot, 0)
        with self.assertRaisesRegex(ValueError, "unbound store spill"):
            store_proof(code, handler["start"], last["address_pc"], entrances(code), 32, {pc})

    def test_second_access_can_still_fail(self):
        text = ALIGNED.replace("accept", "store64(sheet.slots, cursor * 8 + 1, ink)\naccept")
        for registers in (False, True):
            saved, code, handler = inspect(text, registers, records=False)
            first, last = handler["sites"]
            self.assertEqual(saved, 8)
            self.assertEqual(first["proof"]["max_offset"], 24)
            self.assertNotIn("proof", last)
            self.assertEqual(code[last["guard"]][4], 24)
