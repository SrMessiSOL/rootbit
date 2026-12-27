"""Account-first error priority on an unrelated signed sensor report."""
from struct import pack
import unittest

from rb.dispatch import bundle
from test_compact_families import LiteSVM

SOURCE = """program reading
checked integers
input tag:u8 value:u64
account sensor mut owned code:u32 version:u16 status:u8 total:u64
account observer signer mut
require sensor.lamports != 0 else 41
require sensor.code == 23 else 42
require sensor.version == 9 else 43
require sensor.status != 7 else 44
require sensor.total == 18 else 45
sensor.total = sensor.total + value
accept
"""
OPTIONS = dict(decode_first=True, owner_before_size=True, compact_predicates=True,
               errors={"instruction": 51, "owner.sensor": 52, "size.sensor": 53,
                       "signer.observer": 54, "mut.observer": 55, "custom.42": 62})


def build(source=SOURCE, count=5, **flags):
    return bundle([(1, source)], header_guards={source: count}, **{**OPTIONS, **flags})


class Ordering(unittest.TestCase):
    def test_unsupported_layouts(self):
        for settings in (dict(count=0), dict(count=True), dict(count=6),
                         dict(allow_trailing_input=True), dict(allow_extra_accounts=True),
                         dict(compact_predicates=False), dict(owner_before_size=False),
                         dict(trailing_inputs={SOURCE})):
            with self.assertRaises(ValueError):
                build(**settings)
        for old, new in (("sensor.total == 18", "sensor.total == value"),
                         ("sensor.total == 18", "sensor.total > 18"),
                         ("sensor.code", "observer.lamports"), ("else 45", "else 2147483648"),
                         ("checked integers", ""), ("owned code", "owned prefix code")):
            with self.subTest(new=new), self.assertRaises(ValueError):
                build(SOURCE.replace(old, new))
        other = SOURCE.replace("program reading", "program other")
        with self.assertRaisesRegex(ValueError, "unique exact route"):
            bundle([(1, SOURCE), (1, other)], **OPTIONS, header_guards={SOURCE: 1})


@unittest.skipIf(LiteSVM is None, "requires solders")
class Sensor(unittest.TestCase):
    def test_priority_and_unchanged_acceptance(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        def submit(image, error, *, index=None, signed=True, writable=True, suffix=0, foreign=False,
                   short=False):
            vm = LiteSVM()
            pid, sensor = Pubkey.new_unique(), Pubkey.new_unique()
            payer, observer = Keypair(), Keypair()
            vm.add_program(pid, image)
            for key in (payer, observer):
                vm.airdrop(key.pubkey(), 10**9)
            data = bytearray(pack("<IHBQ", 23, 9, 1, 18))
            if index is not None:
                data[index] = 7
            state = Account(10**8, bytes(data), Pubkey.default() if foreign else pid)
            vm.set_account(sensor, state)
            msg = pack("<BQ", 1, 5) + bytes(suffix)
            ix = Instruction(pid, msg[:1] if short else msg,
                             [AccountMeta(sensor, False, True), AccountMeta(observer.pubkey(), signed, writable)])
            keys = [payer, observer] if signed else [payer]
            tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), keys, vm.latest_blockhash())
            result = vm.send_transaction(tx)
            if error is None:
                self.assertNotIsInstance(result, FailedTransactionMetadata)
                self.assertEqual(vm.get_account(sensor), Account(10**8, pack("<IHBQ", 23, 9, 1, 23), pid))
            else:
                self.assertEqual(result.err(), TransactionErrorInstructionError(0, InstructionErrorCustom(error)))
                self.assertEqual(vm.get_account(sensor), state)

        control = bundle([(1, SOURCE)], **OPTIONS)
        submit(control, None)
        submit(control, 54, index=0, signed=False)
        submit(control, 51, index=0, suffix=8)
        for ranges in (False, True):
            image = build(typed_ranges=ranges, register_alloc=ranges)
            submit(image, None)
            submit(image, 54, signed=False)
            submit(image, 55, signed=False, writable=False)
            submit(image, 51, suffix=7)
            submit(image, 51, short=True)
            submit(image, 52, foreign=True, suffix=19, signed=False)
            for index, error in ((0, 62), (4, 43), (6, 44), (7, 45)):
                submit(image, error, index=index, signed=False, suffix=19)
