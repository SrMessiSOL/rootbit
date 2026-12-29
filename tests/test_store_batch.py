"""One signed instruction must update the first N counters, preserving timestamps.

The capacity of storage is independent of work done in one invocation. Keep
the row guard on iteration 1001 when the account has room for only 1000 rows.
An invalid row and a late error must both undo the entire batch except fees.
"""

from hashlib import sha256
from importlib.util import find_spec
import json
from struct import pack
import unittest

from rb.dispatch import bundle
from tools.check_bundle import check_bundle


COUNTERS = """program counters
checked integers
record Row timestamp:u64 count:u64
input tag:u8 number:u64 amount:u64
account book mut owned revision:u8 rows:opaque{width}
for slot in 0..number limit 1001
    view mut row = book.rows[slot] as Row
        row.count = row.count + amount
    endview
done
require amount != 17 else 81
accept
"""
WORK = (("0", 0, 3), ("1", 1, 3), ("8", 8, 3), ("1000", 1000, 3),
        ("1001", 1001, 3), ("late", 1000, 17))


def book(counts):
    return bytes([35]) + b"".join(pack("<QQ", 1700000000+i, n) for i, n in enumerate(counts))


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "requires LiteSVM and Z3")
class BatchStores(unittest.TestCase):
    def replay(self, capacity, optimize):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

        routes = [(3, COUNTERS.format(width=16*capacity))]
        options = dict(typed_ranges=True, register_alloc=True, decode_first=True, store_bounds=optimize)
        image = bundle(routes, **options)
        report = check_bundle(routes, image, records=True, fixed_regions=True, **options)
        self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
        handler, = report["handlers"]
        member, = handler["assignments"]
        site, = handler["sites"]
        self.assertEqual((member["capacity"], member["field"], member["pcs"]),
                         (capacity, "count", [site["pc"]]))
        if optimize:
            self.assertIsNone(site["guard"])
            self.assertEqual(site["proof"]["capacity"], capacity)
            self.assertEqual(site["proof"]["max_offset"], 16*capacity-8)
        else:
            self.assertIsNotNone(site["guard"])

        vm = LiteSVM()
        payer = Keypair.from_seed(bytes([24])*32)
        program, key = [Pubkey.from_bytes(bytes([i])*32) for i in (64, 98)]
        vm.add_program(program, image)
        vm.airdrop(payer.pubkey(), 10**9)
        counts = list(range(capacity))
        vm.set_account(key, Account(10**9, book(counts), program))
        costs, receipts = {}, []
        for label, number, amount in WORK:
            data = pack("<BQQ", 3, number, amount)
            ix = Instruction(program, data, [AccountMeta(key, False, True)])
            tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
            balance = vm.get_balance(payer.pubkey())
            result = vm.send_transaction(tx)
            failed = isinstance(result, FailedTransactionMetadata)
            error = 13 if number > capacity else 81 if amount == 17 else None
            self.assertEqual(failed, error is not None, label)
            if failed:
                self.assertEqual(result.err(), TransactionErrorInstructionError(
                    0, InstructionErrorCustom(error)), label)
            else:
                for i in range(number):
                    counts[i] += amount
            meta = result.meta() if failed else result
            self.assertEqual(vm.get_account(key), Account(10**9, book(counts), program), label)
            self.assertEqual(vm.get_balance(payer.pubkey()), balance - meta.fee(), label)
            self.assertFalse(any(meta.inner_instructions()), label)
            costs[label] = meta.compute_units_consumed()
            receipts.append((bytes(tx), meta.fee()))
        return dict(elf_bytes=len(image), sha256=report["elf_sha256"], cu=costs), receipts

    def test_batch_work_vs_capacity(self):
        controls = {}
        for capacity in (1000, 4096):
            baseline, signed = self.replay(capacity, False)
            candidate, replayed = self.replay(capacity, True)
            self.assertEqual(replayed, signed)
            self.assertLess(candidate["elf_bytes"], baseline["elf_bytes"])
            for label, number, _ in WORK:
                # One redundant comparison avoided per executed store, even on rollback.
                self.assertEqual(baseline["cu"][label] - candidate["cu"][label],
                                 min(number, capacity), label)
                if number <= 1000:
                    cost = (baseline["cu"][label], candidate["cu"][label])
                    self.assertEqual(controls.setdefault(label, cost), cost)
            if __name__ == "__main__":
                print(json.dumps(dict(rows=capacity, proofs=1, baseline=baseline, candidate=candidate)))


if __name__ == "__main__":
    unittest.main()
