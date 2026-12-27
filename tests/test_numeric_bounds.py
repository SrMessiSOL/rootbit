"""Independent linked-image controls for numeric array provenance and bounds."""
from importlib.util import find_spec
from struct import pack, pack_into
import unittest
from unittest.mock import patch

from rb.dispatch import bundle
from tools.check_bundle import _Layout, check_bundle
from tools.check_writes import decode


LOG = """program log
checked integers
input tag:u8 slot:u64 reading:u64
account station mut owned version:u8 levels:u64[6] total:u64
let before:u64 = station.levels[slot]
station.levels[slot] = reading
station.total = station.total + reading - before
accept
"""
WEEK = """program lights
checked integers
input tag:u8 day:u8 colors:u8[7]
account record mut owned head:u8 schedule:u8[7] tail:u64
let color:u8 = colors[day]
record.schedule[day] = color
require record.schedule[day] > 0 else 21
accept
"""
METER = """program meter
checked integers
input tag:u8 offset:u64
account meter mut owned points:u64[4] total:u64
var sum:u64 = 0
for i in 0..4
    let value:u64 = meter.points[i]
    sum = sum + value
done
meter.total = sum
accept
"""
ROUTES = [(1, LOG), (7, WEEK), (3, LOG)]
MAX = (1 << 64) - 1


def profile(allocated):
    return dict(decode_first=True, long_dispatch=True, register_alloc=allocated,
                typed_ranges=allocated)


def cases():
    levels = (2, 3, 5, 7, 11, 13)
    initial = pack("<B7Q", 1, *levels, sum(levels))
    for slot, reading, error in ((0, 4, None), (5, 0, None), (6, MAX, 13),
                                 (MAX, 0, 13), (1, MAX, 11)):
        after = initial
        if error is None:
            update = list(levels)
            update[slot] = reading
            after = pack("<B7Q", 1, *update, sum(update))
        yield pack("<BQQ", 3 if slot == 0 else 1, slot, reading), initial, error, after
    initial = pack("<B7sQ", 5, b"abcdefg", MAX)
    for day, error in ((0, None), (6, None), (3, 21), (7, 13), (255, 13)):
        colors = bytes([255, 2, 3, 0, 5, 6, 146])
        after = initial if error else initial[:day+1] + colors[day:day+1] + initial[day+2:]
        yield bytes([7, day]) + colors, initial, error, after


def replay(image):
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata

    payer = Keypair.from_seed(bytes([101])*32)
    program, state = [Pubkey.from_bytes(bytes([i])*32) for i in (102, 103)]
    units = []
    for data, before, error, after in cases():
        vm = LiteSVM()
        vm.add_program(program, image)
        vm.airdrop(payer.pubkey(), 10**9)
        vm.set_account(state, Account(10**8, before, program))
        ix = Instruction(program, data, [AccountMeta(state, False, True)])
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        if failed != (error is not None) or (failed and f"Custom({error})" not in str(result.err())):
            raise AssertionError((data, result, error))
        if vm.get_account(state).data != after:
            raise AssertionError(("unexpected account bytes", data))
        units.append((result.meta() if failed else result).compute_units_consumed())
    return units


@unittest.skipUnless(find_spec("z3"), "install z3-solver for numeric checks")
class NumericBounds(unittest.TestCase):
    def test_linked_inventory(self):
        for allocated in (False, True):
            options = profile(allocated)
            image = bundle(ROUTES, **options)
            with self.assertRaisesRegex(ValueError, "no dynamic"):
                check_bundle(ROUTES, image, **options)
            report = check_bundle(ROUTES, image, numeric=True, **options)
            first, second = report["handlers"]
            self.assertEqual(first["selectors"], [1, 3])
            read, write = first["numeric_sites"]
            self.assertEqual([s["kind"] for s in (read, write)], ["read", "write"])
            self.assertEqual((write["width"], write["offset"], write["capacity"]), (8, 1, 6))
            self.assertEqual(read["base_pc"], write["base_pc"])
            self.assertEqual(write["spill"] is None, allocated)
            colors, update, check = second["numeric_sites"]
            self.assertEqual((colors["account"], colors["width"], colors["offset"]), (None, 1, 2))
            self.assertEqual((update["account"], update["offset"]), ("record", 1))
            self.assertEqual(check["capacity"], 7)
            self.assertNotEqual(colors["base_pc"], check["base_pc"])

    def test_frame_base_and_loop(self):
        fifth = LOG.replace("account station", "account a signer\naccount b signer\n"
                            "account c signer\naccount d signer\naccount station")
        fifth = fifth.replace("mut owned", "mut owned prefix")
        for alloc in (False, True):
            opts = dict(profile(alloc), outline=True, long_dispatch=False)
            routes = [(12, fifth), (13, METER)]
            image = bundle(routes, **opts)
            h, m = check_bundle(routes, image, numeric=True, **opts)["handlers"]
            read, write = h["numeric_sites"]
            self.assertEqual(decode(image)[write["base_pc"]][:3], (0x7b, 10, 1))
            self.assertEqual(m["numeric_sites"][0]["capacity"], 4)
            wrong = bytearray(image)
            wrong[120+8*(read["guard_pc"]+2)+2] ^= 8
            with self.assertRaisesRegex(ValueError, "unexpected instruction"):
                check_bundle(routes, bytes(wrong), numeric=True, **opts)

    def test_combined_reads(self):
        mixed = LOG.replace("station.total =", "require load8(station, 0) == 1 else 23\nstation.total =")
        routes = [(31, mixed)]
        opts = profile(True)
        image = bundle(routes, **opts)
        h, = check_bundle(routes, image, numeric=True, reads=True, **opts)["handlers"]
        self.assertEqual(len(h["scalar_reads"]), 1)
        self.assertEqual(len(h["numeric_sites"]), 2)

    def test_word_input_and_error_destination(self):
        source = WEEK.replace("colors:u8", "colors:u64").replace("schedule:u8", "schedule:u64")
        routes = [(7, source.replace("color:u8", "color:u64"))]
        image = bundle(routes)
        h, = check_bundle(routes, image, numeric=True)["handlers"]
        first, _, _ = h["numeric_sites"]
        self.assertEqual((first["account"], first["offset"], first["width"]), (None, 2, 8))
        guard = first["guard_pc"]
        fail = guard + 1 + decode(image)[guard][3]
        wrong = bytearray(image)
        wrong[120+8*fail+4] ^= 1
        with self.assertRaisesRegex(ValueError, "unexpected instruction"):
            check_bundle(routes, bytes(wrong), numeric=True)

    def test_unproved_account_bindings(self):
        # A dispatch tail supplies a separate pointer to the instruction length.
        other = LOG.replace("let before", "account observer signer\nlet before")
        routes = [(1, LOG), (2, other)]
        opts = dict(decode_first=True, allow_extra_accounts=True)
        with self.assertRaisesRegex(ValueError, "unsupported numeric ABI"):
            check_bundle(routes, bundle(routes, **opts), numeric=True, **opts)

    def test_broken_relocation_and_backedge(self):
        routes = [(13, METER)]
        image = bundle(routes)
        h, = check_bundle(routes, image, numeric=True)["handlers"]
        read, = h["numeric_sites"]
        place = _Layout.place

        def drop(layout, source, start, size, retained):
            mapping = {i: i for i in range(size) if i+start != read["guard_pc"]}
            place(layout, source, start, size, mapping)

        with patch.object(_Layout, "place", drop), self.assertRaisesRegex(ValueError, "split"):
            check_bundle(routes, image, numeric=True)
        # The address base must survive instructions after the last physical
        # array read if a later iteration can still reach that same site.
        wrong = bytearray(image)
        pack_into("<BBhi", wrong, 120+8*read["end"], 0xbf, 0x26, 0, 0)
        with self.assertRaisesRegex(ValueError, "numeric base overwritten"):
            check_bundle(routes, bytes(wrong), numeric=True)

    def test_altered_guards_offsets_spills_and_widths(self):
        for alloc in (False, True):
            opts = profile(alloc)
            image = bundle(ROUTES, **opts)
            a, b = check_bundle(ROUTES, image, numeric=True, **opts)["handlers"]
            load, store = a["numeric_sites"]
            source, dest, _ = b["numeric_sites"]
            changes = [
                (source["base_pc"], 2), (source["guard_pc"]+1, 2), (source["pc"], 0),
                (load["base_pc"], 1), (load["guard_pc"], 4), (load["guard_pc"]+1, 4),
                (load["guard_pc"]+2, 1), (load["guard_pc"]+3, 1), (load["pc"], 2),
                (store["pc"], 0), (store["pc"], 2), (dest["pc"], 1),
                (dest["pc"]-1 if alloc else dest["pc"]-2, 4)]
            if not alloc:
                changes.append((store["pc"]-1, 2))
            for pc, byte in changes:
                with self.subTest(allocated=alloc, pc=pc, byte=byte):
                    wrong = bytearray(image)
                    wrong[120+8*pc+byte] ^= 1
                    with self.assertRaisesRegex(ValueError, "unexpected instruction"):
                        check_bundle(ROUTES, bytes(wrong), numeric=True, **opts)

    def test_predecessor_clobber_and_guard_bypass(self):
        image = bundle(ROUTES)
        h, _ = check_bundle(ROUTES, image, numeric=True)["handlers"]
        read, write = h["numeric_sites"]
        for op, regs, displacement, error in (
            (0xbf, 0x26, 0, "numeric base overwritten"),
            (0x73, 0x2a, -7, "numeric ABI slot overwritten"),
            (0x05, 0, write["pc"]-read["start"], "external jump into numeric"),
        ):
            wrong = bytearray(image)
            pack_into("<BBhi", wrong, 120+8*(read["start"]-1), op, regs, displacement, 0)
            with self.assertRaisesRegex(ValueError, error):
                check_bundle(ROUTES, bytes(wrong), numeric=True)

    @unittest.skipUnless(find_spec("solders"), "install signed VM")
    def test_rollback_after_numeric_store(self):
        for alloc in (False, True):
            opts = profile(alloc)
            image = bundle(ROUTES, **opts)
            check_bundle(ROUTES, image, numeric=True, **opts)
            self.assertEqual(len(replay(image)), 10)
