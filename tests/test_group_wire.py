"""Instruction byte ranges and bounded dispatch on independent sensor records."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb.dispatch import bundle
from tools.check_bundle import check_bundle

METER = """program meter
checked integers
input selector:u8 offset:u64
account meter mut owned count:u64 sample:u64 high:u64
meter.count = wire_len()
meter.sample = wire64(offset)
meter.high = wire8(offset + 7)
accept
"""
EMPTY = """program reset
checked integers
input selector:u8
account meter mut owned count:u64
meter.count = 0
accept
"""
GROUP = """program tally
checked integers
input selector:u8
account meter mut owned count:u64
account sensors remaining group 3 sensor owned reading:u64
for i in 0..len(sensors)
    sensor.reading = key_word(sensor, 3) + wire8(i + 1)
done
meter.count = len(sensors)
accept
"""
ROUTES = [(7, EMPTY), (7, GROUP), (8, METER)]
FLAGS = dict(decode_first=True, group_fallback=True, trailing_inputs={GROUP, METER, EMPTY},
             errors={"instruction": "InvalidInstructionData", "extra_accounts": "InvalidArgument"})


class Validation(unittest.TestCase):
    def test_dispatch_requires_an_unambiguous_count(self):
        with self.assertRaisesRegex(ValueError, "unambiguous"):
            bundle(ROUTES, **dict(FLAGS, group_fallback=False))
        another = GROUP.replace("tally", "idle")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            bundle([*ROUTES, (7, another)], **dict(FLAGS, trailing_inputs=FLAGS["trailing_inputs"] | {another}))
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            fixed = EMPTY.replace("meter.count =", "account other signer\nmeter.count =")
            bundle([(7, GROUP), (7, fixed)], decode_first=True, group_fallback=True, trailing_inputs={GROUP, fixed})

    def test_key_index_and_scope(self):
        for bad in ("key_word(sensor, 4)", "key_word(sensor, i)", "key_word(unknown, 0)",
                    "key_word(sensor, 0, 1)", "wire8()", "wire_len(1)", "wire64(1, 0)"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bundle([(7, GROUP.replace("key_word(sensor, 3)", bad))], decode_first=True)

    @unittest.skipUnless(find_spec("z3"), "requires z3")
    def test_linked(self):
        image = bundle(ROUTES, **FLAGS)
        report = check_bundle(ROUTES, image, reads=True, **FLAGS)
        self.assertEqual(len(report["handlers"]), 3)


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class Replay(unittest.TestCase):
    def test_exact_end_wraparound_and_late_rollback(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorFieldless as Err, TransactionErrorInstructionError
        payer, pid = Keypair(), Pubkey.new_unique()
        keys = [Pubkey.from_bytes(bytes([n])*24 + pack("<Q", n)) for n in range(1, 6)]
        bad = Err.InvalidInstructionData
        for opts in ({}, dict(typed_ranges=True, register_alloc=True, compact_scan=True, long_dispatch=True)):
            image = bundle(ROUTES, **FLAGS, **opts)

            def send(data, count, expected=None):
                vm = LiteSVM()
                vm.add_program(pid, image)
                vm.airdrop(payer.pubkey(), 10**9)
                metas = []
                before = {}
                for key in keys[:count]:
                    value = bytes(24 if data[0] == 8 else 8)
                    before[key] = Account(10**8, value, pid)
                    vm.set_account(key, before[key])
                    metas.append(AccountMeta(key, False, True))
                tx = Transaction.new_signed_with_payer([Instruction(pid, data, metas)], payer.pubkey(),
                                                       [payer], vm.latest_blockhash())
                result = vm.send_transaction(tx)
                self.assertEqual(isinstance(result, FailedTransactionMetadata), expected is not None, result)
                if expected is not None:
                    self.assertEqual(result.err(), TransactionErrorInstructionError(0, expected))
                    self.assertEqual(before, {key: vm.get_account(key) for key in before})
                return [vm.get_account(key).data for key in before]

            x = 0xf0e0d0c0b0a09080
            self.assertEqual(send(pack("<BQQ", 8, 9, x), 1), [pack("<QQQ", 17, x, 240)])
            for offset in (10, 17, 2**64-1):
                send(pack("<BQQ", 8, offset, x), 1, bad)
            self.assertEqual(send(bytes([7, 9]), 1), [bytes(8)])
            self.assertEqual(send(bytes([7, 2, 4, 6]), 4), [pack("<Q", n) for n in (3, 4, 7, 10)])
            send(bytes([7, 2, 4]), 4, bad)
            send(bytes([7, 2, 4, 6, 8]), 5, Err.InvalidArgument)
