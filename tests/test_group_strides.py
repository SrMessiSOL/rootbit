"""Bind the minimum instruction span to a bounded number of owned accounts."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb.dispatch import bundle
from tools.check_bundle import check_bundle

SAMPLES = """program observe
checked integers
input tag:u8 approved:u8
account meter mut owned count:u64
account samples remaining group 16 sample owned reading:u64
for i in 0..len(samples)
    sample.reading = wire64(2+i*12)
done
meter.count = len(samples)
require approved == 1 else 88
accept
"""
RESET = """program reset
checked integers
input tag:u8
account meter mut owned count:u64
meter.count = 99
accept
"""
FLAGS = dict(decode_first=True, trailing_inputs={SAMPLES}, group_input_strides={SAMPLES: 12},
             errors={"instruction": "InvalidInstructionData", "extra_accounts": "InvalidArgument"})


class Strides(unittest.TestCase):
    def test_requires_known_owned_group_with_suffixes_and_immediate_stride(self):
        for policy in ([], {SAMPLES: True}, {SAMPLES: 0}, {SAMPLES: 2**31}, {SAMPLES: -1}, {RESET: 1}):
            with self.assertRaisesRegex(ValueError, "stride"):
                bundle([(4, SAMPLES)], **dict(FLAGS, group_input_strides=policy))
        with self.assertRaisesRegex(ValueError, "stride"):
            bundle([(4, SAMPLES)], **dict(FLAGS, trailing_inputs=set()))
        with self.assertRaisesRegex(ValueError, "owned group"):
            bundle([(4, RESET)], **dict(FLAGS, trailing_inputs={RESET}, group_input_strides={RESET: 1}))

    @unittest.skipUnless(find_spec("solders"), "install the pinned VM")
    def test_required_padding_capacity_suffixes_and_rollback(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import (
            InstructionErrorCustom, InstructionErrorFieldless as Err, TransactionErrorInstructionError,
        )
        payer, pid = Keypair(), Pubkey.new_unique()
        keys = [Pubkey.new_unique() for _ in range(18)]
        bad = Err.InvalidInstructionData
        for fixed in (False, True):
            routes = [(4, SAMPLES)]
            flags = dict(FLAGS)
            if fixed:
                routes += [(4, RESET)]
                flags.update(group_fallback=True, trailing_inputs={SAMPLES, RESET}, compact_scan=True,
                             register_alloc=True, typed_ranges=True, long_dispatch=True)
            image = bundle(routes, **flags)
            check_bundle(routes, image, reads=True, **flags)

            def send(n, wire, error=None, readonly=False):
                vm = LiteSVM()
                vm.add_program(pid, image)
                vm.airdrop(payer.pubkey(), 10**9)
                before = Account(10**8, bytes(8), pid)
                accounts = keys[:1+n]
                for k in accounts:
                    vm.set_account(k, before)
                metas = [AccountMeta(k, False, not readonly) for k in accounts]
                tx = Transaction.new_signed_with_payer([Instruction(pid, wire, metas)], payer.pubkey(),
                                                        [payer], vm.latest_blockhash())
                result = vm.send_transaction(tx)
                self.assertEqual(isinstance(result, FailedTransactionMetadata), error is not None, result)
                if error is not None:
                    self.assertEqual(result.err(), TransactionErrorInstructionError(0, error))
                    self.assertEqual([vm.get_account(k) for k in accounts], [before]*len(accounts))
                else:
                    values = [99 if fixed and n == 0 else n, *range(11, 11+n)]
                    for k, v in zip(accounts, values, strict=True):
                        self.assertEqual(vm.get_account(k), Account(10**8, pack("<Q", v), pid))

            for n in (0, 1, 3, 16):
                wire = bytes([4, 1])+b"".join(pack("<QI", 11+i, 0) for i in range(n))
                send(n, wire)
                send(n, wire+b"suffix")
                if n or not fixed:
                    # The handler never reads the last four bytes. Missing padding
                    # must still fail before the mutability checks or any stores.
                    send(n, wire[:-1], bad)
                    send(n, wire[:-1], bad, readonly=True)
                    send(n, bytes([4, 0])+wire[2:], InstructionErrorCustom(88))
            send(17, bytes([4, 1]), Err.InvalidArgument)
