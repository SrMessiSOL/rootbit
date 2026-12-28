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

    def test_only_proved_prefix_reads_use_the_group_span(self):
        for offset, count in (("2+i*12", 1), ("6+12*i", 1), ("7+12*i", 0),
                              ("2+i*13", 0), ("i*i", 0), ("2+i*12+u64(approved)", 0)):
            src = SAMPLES.replace("2+i*12", offset)
            routes = [(4, src)]
            base = dict(FLAGS, typed_ranges=True, trailing_inputs={src}, group_input_strides={src: 12})
            flags = dict(base, group_wire_bounds=True)
            original = bundle(routes, **base)
            image = bundle(routes, **flags)
            report = check_bundle(routes, image, reads=True, **flags)
            self.assertEqual(len(report["handlers"][0].get("wire_bounds", [])), count)
            if count:
                self.assertLess(len(image), len(original))
                with self.assertRaisesRegex(ValueError, "read checks"):
                    check_bundle(routes, image, **flags)
                with self.assertRaises(ValueError):
                    check_bundle(routes, original, reads=True, **flags)
            else:
                self.assertEqual(image, original)
        with self.assertRaisesRegex(ValueError, "wire bounds"):
            bundle([(4, SAMPLES)], **FLAGS, group_wire_bounds=True)

    def test_rederive_wire_width_and_offset_from_ir(self):
        from unittest.mock import patch
        from rb import groups
        flags = dict(FLAGS, typed_ranges=True, group_wire_bounds=True)
        routes = [(4, SAMPLES)]
        image = bundle(routes, **flags)
        prior = groups.wire_prefix

        def claim_smaller_offset(c, index):
            prior(c, index)
            for pos, (node, start, a, b, width) in c.wire_sites.items():
                c.wire_sites[pos] = node, start, a, b-1, width

        # Changing the claim alone leaves the exact same ELF. Re-linking
        # cannot detect this without deriving the offset independently.
        with patch.object(groups, "wire_prefix", claim_smaller_offset):
            self.assertEqual(image, bundle(routes, **flags))
            with self.assertRaisesRegex(ValueError, "record address disagrees"):
                check_bundle(routes, image, reads=True, **flags)

    def test_no_break_can_skip_an_owned_header(self):
        for body in ("break", "if approved == 1\n        break\n    end"):
            src = SAMPLES.replace("sample.reading = wire64(2+i*12)", body)
            with self.assertRaisesRegex(ValueError, "break"):
                bundle([(4, src)], decode_first=True, trailing_inputs={src})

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
        for fixed, fast in ((False, False), (True, False), (False, True), (True, True)):
            source = SAMPLES
            if fast:
                source = source.replace("    sample.reading = wire64(2+i*12)", """    let x:u64 = wire64(2+i*12)
    for j in 0..3
        sample.reading = x+j
        if approved == 1
            break
        end
    done""")
            routes = [(4, source)]
            flags = dict(FLAGS, trailing_inputs={source}, group_input_strides={source: 12},
                         group_wire_bounds=fast, typed_ranges=fast)
            if fixed:
                routes += [(4, RESET)]
                flags.update(group_fallback=True, trailing_inputs={source, RESET}, compact_scan=True,
                             register_alloc=True, typed_ranges=True, long_dispatch=True)
            image = bundle(routes, **flags)
            audit = check_bundle(routes, image, reads=True, **flags)
            if fast:
                self.assertEqual(sum(len(h.get("wire_bounds", [])) for h in audit["handlers"]), 1)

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
