"""A fixed record update changes only the requested member.

Each dispatch handler must select a member inside its own opaque field.
An invalid position must precede arithmetic or a later application failure.
A failure must undo all earlier writes in the transaction, except for fees.
Vary capacity independently of instruction count. Register allocation may
change the image and costs. Within each profile, offline verification must
leave executable bytes and signed transaction costs unchanged.
"""

from hashlib import sha256
import json
from importlib.util import find_spec
from struct import pack, pack_into, unpack_from
import unittest

from rb import ir
from rb.dispatch import bundle
from rb.language import Program
from tools.check_bundle import check_bundle


MILEAGE = """program odometer
checked integers
record Entry serial:u64 distance:u64
input tag:u8 slot:u64 delta:u64
account fleet mut owned version:u64 vehicles:opaque{width}
view mut entry = fleet.vehicles[slot] as Entry
    entry.distance = entry.distance + delta
endview
require delta != 17 else 81
accept
"""

WEATHER = """program weather
checked integers
record Report timestamp:u64 level:u64 state:u8
input tag:u8 slot:u64 mark:u8
account station mut owned code:u8 readings:opaque{width}
view mut selected = station.readings[slot] as Report
    selected.state = mark
endview
require mark != 0 else 82
accept
"""

MAX = (1 << 64) - 1


def routes(capacity):
    return [(3, MILEAGE.format(width=capacity * 16)), (7, WEATHER.format(width=capacity * 17))]


def cases(capacity):
    # Instruction count varies independently of physical account capacity.
    for family, tag, late in (("fleet", 3, 17), ("weather", 7, 0)):
        for label, slot, value in (
            ("first", 0, 252), ("last", capacity-1, 253),
            ("past", capacity, late), ("max", MAX, late), ("late", 0, late),
        ):
            yield family + "_" + label, [(tag, slot, value)]
        yield family + "_eight", [(tag, i % capacity, 254 - i % 3) for i in range(8)]
    yield "overflow", [(3, 0, MAX)]
    yield "commit_both", [(7, 0, 255), (3, capacity-1, 1)]
    yield "undo_both", [(3, 0, 2), (7, capacity-1, 0)]
    yield "undo_first", [(7, 0, 252), (3, capacity, 17)]


def model(before, messages, capacity):
    # Independent wire layouts, with no compiler or verifier metadata.
    after = {tag: bytearray(data) for tag, data in before.items()}
    for i, (tag, slot, value) in enumerate(messages):
        if slot >= capacity:
            return before, (i, 13)
        if tag == 3:
            offset = 8 + 16*slot + 8
            distance, = unpack_from("<Q", after[tag], offset)
            if distance + value > MAX:
                return before, (i, 11)
            pack_into("<Q", after[tag], offset, distance + value)
            if value == 17:
                return before, (i, 81)
        else:
            after[tag][1 + 17*slot + 16] = value
            if value == 0:
                return before, (i, 82)
    return {tag: bytes(data) for tag, data in after.items()}, None


class FixedRecordTransactions(unittest.TestCase):
    def test_first_unsupported_capacity(self):
        # Declaration only. No VM account allocation or CU claim at this size.
        for source, stride, header in ((MILEAGE, 16, 8), (WEATHER, 17, 1)):
            count = ((10 << 20) - header) // stride
            program = Program(ir.encode(source.format(width=count * stride)))
            self.assertEqual(next(iter(program.accounts.values())).size, header + count * stride)
            with self.assertRaisesRegex(ValueError, "packed account too large"):
                Program(ir.encode(source.format(width=(count+1) * stride)))

    def replay(self, image, capacity):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        pid = Pubkey.from_bytes(bytes([103])*32)
        keys = {tag: Pubkey.from_bytes(bytes([tag])*32) for tag in (3, 7)}
        payer = Keypair.from_seed(bytes([105])*32)
        vm = LiteSVM()
        vm.add_program(pid, image)
        vm.airdrop(payer.pubkey(), 10**9)
        state = {}
        for tag, size in ((3, 8 + 16*capacity), (7, 1 + 17*capacity)):
            state[tag] = (bytes(range(1, 252)) * (size//251 + 1))[:size]
            vm.set_account(keys[tag], Account(10**9, state[tag], pid))

        costs, receipts = {"success": {}, "rejected": {}}, []
        for label, messages in cases(capacity):
            state, error = model(state, messages, capacity)
            ixs = [Instruction(pid, pack("<BQQ" if tag == 3 else "<BQB", tag, slot, value),
                               [AccountMeta(keys[tag], False, True)])
                   for tag, slot, value in messages]
            tx = Transaction.new_signed_with_payer(ixs, payer.pubkey(), [payer], vm.latest_blockhash())
            balance = vm.get_balance(payer.pubkey())
            result = vm.send_transaction(tx)
            failed = isinstance(result, FailedTransactionMetadata)
            self.assertEqual(failed, error is not None, label)
            if failed:
                index, code = error
                self.assertEqual(result.err(), TransactionErrorInstructionError(
                    index, InstructionErrorCustom(code)), label)
            meta = result.meta() if failed else result
            self.assertFalse(any(meta.inner_instructions()), label)
            self.assertEqual(vm.get_balance(payer.pubkey()), balance - meta.fee(), label)
            for tag, key in keys.items():
                self.assertEqual(vm.get_account(key), Account(10**9, state[tag], pid), label)
            costs["rejected" if failed else "success"][label] = meta.compute_units_consumed()
            receipts.append((bytes(tx), meta.fee()))
        return costs, receipts

    @unittest.skipUnless(find_spec("solders") and find_spec("z3"), "requires LiteSVM and Z3")
    def test_linked_member_frames(self):
        for registers in (False, True):
            self.compare_capacity(registers)

    def compare_capacity(self, registers):
        options = dict(typed_ranges=True, register_alloc=registers, decode_first=True)
        baseline = None
        # Step across the old signed displacement ceiling for each record layout.
        for capacity in (2, 1922, 1923, 2041, 2042, 4096):
            with self.subTest(capacity=capacity, register_alloc=registers):
                sources = routes(capacity)
                image = bundle(sources, **options)
                before = self.replay(image, capacity)
                report = check_bundle(sources, image, records=True, fixed_regions=True, **options)
                self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
                self.assertEqual(sorted(h["selectors"] for h in report["handlers"]), [[3], [7]])
                for handler in report["handlers"]:
                    tag, = handler["selectors"]
                    site, = handler["sites"]
                    self.assertEqual(len(handler["assignments"]), 1, "missing fixed record certificate")
                    assignment, = handler["assignments"]
                    expected = (("fleet", "distance", 8, 16) if tag == 3
                                else ("station", "state", 16, 17))
                    self.assertEqual((assignment["account"], assignment["field"],
                                      assignment["offset"], assignment["stride"]), expected)
                    self.assertEqual(assignment["pcs"], [site["pc"]])
                rebuilt = bundle(sources, **options)
                self.assertEqual(rebuilt, image)
                after = self.replay(rebuilt, capacity)
                self.assertEqual(after, before)
                costs, _ = before
                self.assertEqual((len(costs["success"]), len(costs["rejected"])), (7, 9))
                if baseline is None:
                    baseline = len(image), costs
                self.assertEqual((len(image), costs), baseline)
                if __name__ == "__main__":
                    max_delta = max(abs(after[0][group][case] - cu)
                                    for group, values in costs.items() for case, cu in values.items())
                    print(json.dumps(dict(rows=capacity, register_alloc=registers,
                                          elf_bytes=len(image), cu=costs,
                                          verification_delta_bytes=len(rebuilt)-len(image),
                                          max_abs_verification_delta_cu=max_delta)))


if __name__ == "__main__":
    unittest.main()
