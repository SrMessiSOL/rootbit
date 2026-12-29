"""A fixed cue sheet changes exactly one 41-byte record per successful instruction.

Both wide members must retain their little-endian halves. The final light
update shares a word with ticks and must preserve all seven preceding bytes.
A later invalid slot must roll back the entire transaction, including any
earlier valid instruction. Vary capacity independently of work performed.
"""
from importlib.util import find_spec
from struct import pack
import unittest

from rb.dispatch import bundle
from tools.check_bundle import check_bundle


CUES = """program cues
checked integers
record Sound tempo:u64 detune:i128
record Cue ...Sound ticks:u128 light:u8
input tag:u8 slot:u64 value:i128 length:u128 on:u8
account sheet mut owned rev:u8 table:opaque{extent}
view mut cue = sheet.table[slot] as Cue
    cue.tempo = 60
    cue.detune = value
    cue.ticks = length
    cue.light = on
    cue.light = 0
endview
accept
"""
OPTIONS = dict(decode_first=True, register_alloc=True, typed_ranges=True,
               compact_math=True, record_bounds=True)
EXTREMES = (-(1 << 127), (1 << 128) - 1)
DISTINCT = (-0x123456789abcdef0011223344556677, 0xFEDCBA98765432109876543210ABCDEF)


def history(capacity):
    first = (0, *EXTREMES)
    last = (capacity - 1, *EXTREMES)
    past = (capacity, *EXTREMES)
    yield "first", [first]
    yield "last", [last]
    yield "past", [past]
    yield "max", [((1 << 64) - 1, *EXTREMES)]
    # Unequal high and low words distinguish a split at the wrong byte.
    update = (capacity - 1, *DISTINCT)
    yield "pair", [first, update]
    yield "rollback", [update, past]


@unittest.skipUnless(find_spec("z3") and find_spec("solders"), "install z3-solver and solders")
class FixedWideReplay(unittest.TestCase):
    def check_frames(self, routes, image, capacity):
        report = check_bundle(routes, image, records=True, fixed_regions=True, reads=True, **OPTIONS)
        handler, = report["handlers"]
        members = handler["assignments"]
        self.assertEqual([(m["field"], len(m["pcs"])) for m in members],
                         [("tempo", 1), ("detune", 2), ("ticks", 2), ("light", 1), ("light", 1)])
        self.assertEqual([(m["offset"], m["window"]) for m in members],
                         [(0, 0), (8, 8), (24, 24), (40, 33), (40, 33)])
        self.assertEqual({(m["origin"], m["stride"], m["capacity"]) for m in members},
                         {(1, 41, capacity)})
        pcs = [pc for m in members for pc in m["pcs"]]
        self.assertEqual(pcs, [site["pc"] for site in handler["sites"]])
        self.assertEqual(len(set(pcs)), 7)
        bindings = {(s["kind"], s["account"], s["field"], s["header"], s["width"])
                    for s in handler["sites"]}
        self.assertEqual(bindings, {("region", "sheet", "table", 1, 41 * capacity)})
        reads = handler["scalar_reads"]
        self.assertEqual([(r["account"], r["width"]) for r in reads], [("sheet", 8)] * 2)
        self.assertEqual([m["read_pc"] for m in members],
                         [None, None, None, reads[0]["pc"], reads[1]["pc"]])
        self.assertLess(pcs[4], reads[0]["pc"])
        self.assertLess(reads[0]["pc"], pcs[5])
        self.assertLess(pcs[5], reads[1]["pc"])
        self.assertLess(reads[1]["pc"], pcs[6])

    def replay(self, image, before, calls):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        payer = Keypair.from_seed(bytes([19]) * 32)
        program, sheet = [Pubkey.from_bytes(bytes([i]) * 32) for i in (53, 65)]
        vm = LiteSVM()
        vm.add_program(program, image)
        vm.airdrop(payer.pubkey(), 10**9)
        vm.set_account(sheet, Account(10**10, before, program))
        instructions = []
        expected = bytearray(before)
        error = None
        for i, (slot, value, ticks) in enumerate(calls):
            data = (pack("<BQ", 3, slot) + value.to_bytes(16, "little", signed=True)
                    + ticks.to_bytes(16, "little") + bytes([101]))
            instructions.append(Instruction(program, data, [AccountMeta(sheet, False, True)]))
            # Compute byte spans independently of the compiler and checker layouts.
            start = 1 + slot * 41
            if start + 41 > len(before):
                self.assertIsNone(error)
                error = TransactionErrorInstructionError(i, InstructionErrorCustom(13))
            else:
                mask = (1 << 64) - 1
                expected[start:start+41] = pack("<5QB", 60, value & mask, (value >> 64) & mask,
                                                ticks & mask, ticks >> 64, 0)
        tx = Transaction.new_signed_with_payer(instructions, payer.pubkey(), [payer],
                                              vm.latest_blockhash())
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        self.assertEqual(result.err() if failed else None, error)
        meta = result.meta() if failed else result
        after = vm.get_account(sheet)
        self.assertEqual(after.data, before if failed else bytes(expected))
        self.assertEqual((after.owner, after.lamports), (program, 10**10))
        self.assertEqual(vm.get_balance(payer.pubkey()), 10**9 - meta.fee())
        self.assertFalse(any(meta.inner_instructions()))
        return meta.compute_units_consumed()

    def test_fixed_cues_across_capacities(self):
        control = None
        for capacity in (1, 2, 32, 1000, 4096):
            with self.subTest(capacity=capacity):
                routes = [(3, CUES.format(extent=capacity * 41))]
                image = bundle(routes, **OPTIONS)
                self.check_frames(routes, image, capacity)
                before = bytes((i * 41 + 1) % 256 for i in range(1 + capacity * 41))
                costs = {name: self.replay(image, before, calls) for name, calls in history(capacity)}
                # Direct indexing does the same work at every capacity. Use the
                # one-row build as the control instead of freezing absolute costs.
                if control is None:
                    control = len(image), costs
                self.assertEqual((len(image), costs), control)
