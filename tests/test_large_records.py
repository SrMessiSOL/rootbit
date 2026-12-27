"""A large table does not require a large machine displacement."""
from importlib.util import find_spec
from struct import pack, pack_into
import unittest

from rb import ir
from rb.dispatch import bundle
from rb.language import Program
from scale.collections.selection import measure, OPTIONS
from tools.check_bundle import check_bundle
from tools.check_writes import check_writes


TRAFFIC = """program traffic
checked integers
record Row calls:u64 distance:u64
input tag:u8 index:u64
account roads mut owned total:u64 lanes:opaque65536
var chosen:u64 = index
require chosen < 4096 else 81
let base:u64 = chosen * 16
let prior:u64 = load64(roads, base + 16)
view mut lane = roads.lanes[chosen] as Row
lane.distance = prior + 1
endview
require index != 7 else 82
accept
"""

METERS = """program meters
checked integers
input tag:u8 index:u64
account book mut owned total:u64 rows:opaque131072
var chosen:u64 = index
require chosen < 8 else 81
let base:u64 = chosen * 24
let first:u64 = load64(book, base + 32672)
let nextv:u64 = load64(book, base + 32680)
let lastv:u64 = load64(book, base + 32688)
let far:u64 = load64(book, base + 130904)
book.total = first + nextv + lastv + far
accept
"""

PREFIX = METERS.replace("owned total:u64 rows:opaque131072", "owned prefix total:u64").replace(
    "var chosen", "require data_len(book) == 131080 else 85\nvar chosen")


def check(text, image=None, enabled=True):
    routes = [(3, text)]
    opts = dict(OPTIONS, record_bounds=enabled)
    if image is None:
        image = bundle(routes, **opts)
    report = check_bundle(routes, image, reads=True, fixed_regions=True, **opts)
    return image, report["handlers"][0]


class LargeDeclarations(unittest.TestCase):
    def test_only_final_fixed_data_can_exceed_direct_reach(self):
        source = """program data
checked integers
account book owned header:u8 rows:opaque10485759
accept
"""
        account = Program(ir.encode(source)).accounts["book"]
        self.assertEqual(account.size, 10485760)
        self.assertEqual(account.fields["rows"][0], 89)
        for variant in (
            source.replace("10485759", "10485760"), source.replace("10485759", "10485761"),
            source.replace("10485759", "33000 tail:u8"),
            source.replace("header:u8", "header:opaque32680").replace("10485759", "16"),
            source.replace("owned", "owned prefix"), source.replace("owned", "mut fresh"),
            source.replace("owned", "mut owned grow"), source.replace("checked integers\n", ""),
        ):
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                Program(ir.encode(variant))


@unittest.skipUnless(find_spec("z3"), "install z3-solver")
class LargeFrames(unittest.TestCase):
    def test_window_shift_reuse_and_fallback(self):
        for source in (METERS, PREFIX):
            image, handler = check(source)
            reads = handler["scalar_reads"]
            self.assertEqual([r["kind"] for r in reads], ["selected"]*4)
            self.assertEqual([r["selection"]["extent"] for r in reads], [131080]*4)
            self.assertEqual([r.get("base_from") for r in reads], [None, None, reads[1]["pc"], None])
            for pc, byte in ((reads[1]["pc"]-1, 4), (reads[2]["pc"], 2)):
                altered = bytearray(image)
                altered[120+8*pc+byte] ^= 1
                with self.assertRaisesRegex(ValueError, "unexpected instruction"):
                    check(source, bytes(altered))
        for text in (METERS.replace("130904", "130905"), PREFIX.replace("131080", "131079"),
                     METERS.replace("let far", "chosen = chosen + 1\nlet far")):
            _, h = check(text)
            self.assertEqual(h["scalar_reads"][-1]["kind"], "guarded")

    def test_fixed_store_matches_region_and_machine_guard(self):
        for opt in (False, True):
            for registers in (False, True):
                site, = check_writes(TRAFFIC, opt, register_alloc=registers, typed_ranges=True,
                                     fixed_regions=True)["sites"]
                self.assertEqual((site["kind"], site["field"], site["header"], site["width"]),
                                 ("region", "lanes", 8, 65536))
        image, h = check(TRAFFIC)
        site, = h["sites"]
        for pc, byte in ((site["pc"], 2), (site["guard"], 4)):
            altered = bytearray(image)
            altered[120+pc*8+byte] ^= 1
            with self.assertRaisesRegex(ValueError, "unproved region"):
                check(TRAFFIC, bytes(altered))


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "install solders and z3-solver")
class LargeRuntime(unittest.TestCase):
    def test_two_programs_beyond_signed_displacements(self):
        rows = measure((2042, 2043, 2048, 4096), (1, 8))
        self.assertEqual(len(rows), 16)
        for family in ("courier", "calibration"):
            selected = [row for row in rows if row["workload"] == family]
            self.assertEqual(len({row["new_bytes"] for row in selected}), 1)
            for count in (1, 8):
                costs = [row["selected"][0]["cu"] for row in selected if row["jobs"] == count]
                self.assertEqual(costs[-1] - costs[0], (4096-2042)*(15 if family == "calibration" else 0))

    def compare(self, source, index, before, expected, status=None):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        program, account = [Pubkey.from_bytes(bytes([n])*32) for n in (51, 52)]
        payer = Keypair.from_seed(bytes([53])*32)
        costs = []
        for enabled in (False, True):
            image, _ = check(source, enabled=enabled)
            bank = LiteSVM()
            bank.add_program(program, image)
            bank.airdrop(payer.pubkey(), 10**9)
            bank.set_account(account, Account(10**9, bytes(before), program))
            ix = Instruction(program, pack("<BQ", 3, index), [AccountMeta(account, False, True)])
            tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], bank.latest_blockhash())
            result = bank.send_transaction(tx)
            self.assertEqual(isinstance(result, FailedTransactionMetadata), status is not None)
            if status is not None:
                self.assertEqual(result.err(), TransactionErrorInstructionError(0, InstructionErrorCustom(status)))
            self.assertEqual(bank.get_account(account).data, bytes(expected))
            costs.append((result.meta() if status is not None else result).compute_units_consumed())
        self.assertLessEqual(costs[1], costs[0])

    def test_last_word_and_late_rollback(self):
        before = pack("<Q", 17) + pack("<QQ", 53, 12)*4096
        for index in (0, 2048, 4095):
            after = bytearray(before)
            pack_into("<Q", after, 16+16*index, 13)
            self.compare(TRAFFIC, index, before, after)
        for index, status in ((7, 82), (4096, 81), (2**64-1, 81)):
            self.compare(TRAFFIC, index, before, before, status)
        self.compare(TRAFFIC, 0, before[:-1], before[:-1], 6)
        self.compare(TRAFFIC, 0, before+b"x", before+b"x", 6)

    def test_crossing_windows(self):
        before = bytearray(131080)
        for k, off in enumerate((32672, 32680, 32688, 130904)):
            pack_into("<Q", before, 24*7+off, 1 << k)
        for source in (METERS, PREFIX):
            self.compare(source, 7, before, pack("<Q", 15)+before[8:])
        self.compare(PREFIX, 7, before[:-1], before[:-1], 85)
        self.compare(METERS.replace("130904", "130905"), 7, before, before, 13)
