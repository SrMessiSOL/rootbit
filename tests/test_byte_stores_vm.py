"""An update may change only the requested bytes, even at the last slot.

The first out-of-range index must reject before the integer conversion.
An invalid conversion or a later failure must undo *both* account writes,
including earlier instructions. The payer alone loses the transaction fee.
"""

from hashlib import sha256
from importlib.util import find_spec
import json
from struct import pack
import unittest

from rb.dispatch import bundle


TICKETS = """program revise
checked integers
record Ticket priority:u8 number:u32 zone:u8 issuer:u64
input tag:u8 slot:u64 priority:u8 zone:u64
account desk mut owned version:u16 tickets:opaque{width}
view mut ticket = desk.tickets[slot] as Ticket
    ticket.priority = priority
    ticket.zone = u8(zone)
endview
require priority != 7 else 81
accept
"""

SENSORS = """program calibrate
checked integers
record Sensor epoch:u64 reading:u32 state:u8
input tag:u8 slot:u64 state:u8
account board mut owned site:u8 sensors:opaque{width}
view mut sensor = board.sensors[slot] as Sensor
    sensor.state = state
endview
require state != 91 else 82
accept
"""


def cases(n):
    # Each expected write is (account tag, absolute data offset, new byte).
    # No compiler layout or generated instruction participates in this oracle.
    last = n - 1
    yield "first", [(3, 0, 0, 255)], [(3, 2, 0), (3, 7, 255)], None
    yield "last", [(7, last, 255)], [(7, 13*n, 255)], None
    yield "both", [(3, last, 255, 0), (7, 0, 0)], [
        (3, 2 + 14*last, 255), (3, 7 + 14*last, 0), (7, 13, 0)], None
    yield "repeated", [(7, 0, 9), (7, 0, 11)], [(7, 13, 11)], None
    yield "bad slot before conversion", [(3, n, 7, 256)], [], (0, 13)
    yield "max slot before guard", [(7, 2**64-1, 91)], [], (0, 13)
    yield "conversion before guard", [(3, last, 7, 256)], [], (0, 11)
    yield "late guard", [(3, last, 7, 12)], [], (0, 81)
    yield "rollback both", [(3, 0, 8, 44), (7, last, 91)], [], (1, 82)
    yield "rollback overflow", [(7, 0, 8), (3, 0, 9, 256)], [], (1, 11)


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class ByteStoresVM(unittest.TestCase):
    def replay(self, image, n):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        program = Pubkey.from_bytes(bytes([103])*32)
        payer = Keypair.from_seed(bytes([105])*32)
        keys = {tag: Pubkey.from_bytes(bytes([tag])*32) for tag in (3, 7)}
        vm = LiteSVM()
        vm.add_program(program, image)
        vm.airdrop(payer.pubkey(), 10**9)
        state = {}
        for tag, size in ((3, 2 + 14*n), (7, 1 + 13*n)):
            state[tag] = bytearray((bytes(range(1, 252)) * (1 + size//251))[:size])
            vm.set_account(keys[tag], Account(10**9, bytes(state[tag]), program))

        receipts, costs = [], {}
        for label, messages, writes, error in cases(n):
            calls = [Instruction(program, pack("<BQBQ" if tag == 3 else "<BQB", tag, *args),
                                 [AccountMeta(keys[tag], False, True)]) for tag, *args in messages]
            tx = Transaction.new_signed_with_payer(calls, payer.pubkey(), [payer], vm.latest_blockhash())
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
            self.assertEqual(meta.fee(), 5000, label)
            self.assertEqual(vm.get_balance(payer.pubkey()), balance - meta.fee(), label)
            for tag, offset, value in writes:
                state[tag][offset] = value
            for tag, key in keys.items():
                self.assertEqual(vm.get_account(key), Account(10**9, bytes(state[tag]), program),
                                 f"{label} account {tag}")
            receipts.append((bytes(tx), meta.fee()))
            costs[label] = meta.compute_units_consumed()
        return receipts, costs

    def test_oracle_catches_shared_wrong_value(self):
        # If both profiles wrote priority instead of zone, comparing them
        # with one another would miss the first record's missing 255.
        wrong = TICKETS.format(width=28).replace("u8(zone)", "priority")
        for enabled in (False, True):
            image = bundle([(3, wrong)], typed_ranges=True, register_alloc=True,
                           decode_first=True, byte_stores=enabled)
            with self.assertRaisesRegex(AssertionError, "first account 3"):
                self.replay(image, 2)

    def test_fixed_bytes(self):
        opts = dict(typed_ranges=True, register_alloc=True, decode_first=True)
        for n in (2, 4096):
            with self.subTest(capacity=n):
                routes = [(3, TICKETS.format(width=14*n)), (7, SENSORS.format(width=13*n))]
                old = bundle(routes, **opts)
                signed, control = self.replay(old, n)
                self.assertEqual(old, bundle(routes, byte_stores=False, **opts))
                new = bundle(routes, byte_stores=True, **opts)
                replayed, candidate = self.replay(new, n)
                self.assertEqual(replayed, signed)
                self.assertLess(len(new), len(old))
                for label, cu in control.items():
                    self.assertLessEqual(candidate[label], cu, label)
                for label in ("first", "last", "both", "repeated"):
                    self.assertLess(candidate[label], control[label], label)
                if __name__ == "__main__":
                    print(json.dumps(dict(
                        rows=n, options=opts,
                        source_sha256={tag: sha256(src.encode()).hexdigest() for tag, src in routes},
                        tx_sha256={label: sha256(tx).hexdigest()
                                   for label, (tx, _) in zip(control, signed, strict=True)},
                        baseline=dict(elf_bytes=len(old), sha256=sha256(old).hexdigest(), cu=control),
                        byte_stores=dict(elf_bytes=len(new), sha256=sha256(new).hexdigest(), cu=candidate))))


if __name__ == "__main__":
    unittest.main()
