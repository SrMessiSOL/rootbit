"""Compare signed VM receipts for the same build with register allocation off/on."""
from pathlib import Path
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from test_compact_families import LiteSVM, execute, wire


RELOCATE = """program relocation
checked integers
input count:u8 src:u8 dst:u8 units:u64 fee:u64
account store signer mut owned bins:u64[3] fees:u64
let n:u64 = u64(count)
let take:u64 = u64(src)
let give:u64 = u64(dst)
for i in 0..n limit 8
    var due:u64 = 0
    if i > 0
        due = fee * i
    end
    require store.bins[take] >= units + due else 6200
    store.bins[take] = store.bins[take] - (units + due)
    store.bins[give] = store.bins[give] + units
    store.fees = store.fees + due
done
accept
"""

SETTLE = """program Settlement
checked integers
input quantity:u64 price:u64 limit:u64
account payer signer mut
account seller mut
callee system "11111111111111111111111111111111"
let total:u64 = quantity * price + 3
require total <= limit else 6100
invoke(system, [write_sign(payer), write(seller)], [u8(2),u8(0),u8(0),u8(0),u64(total)])
accept
"""


def batch_swap():
    """Adapt the SPL curve to counted orders, keeping the original state layout."""
    src = (Path(ir.__file__).parents[1] / "scale/swap.root").read_text()
    src = src.replace("input amount:u64 minimum:u64", "input tag:u8 count:u8 samples:u8[32]")
    head, body = src.split("require amount > 0")
    return head + """let n:u64 = u64(count)
for i in 0..n limit 8
let amount:u64 = u64(samples[4*i]) + 256 * u64(samples[4*i+1])
let minimum:u64 = u64(samples[4*i+2]) + 256 * u64(samples[4*i+3])
require amount > 0""" + body.replace("accept", "done\naccept")


def settle(image, message):
    from solders.instruction import Instruction, AccountMeta
    from solders.keypair import Keypair
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata

    vm = LiteSVM()
    payer = Keypair.from_seed(bytes([31]) * 32)
    seller, program = (Pubkey.from_bytes(bytes([k]) * 32) for k in (32, 33))
    vm.add_program(program, image)
    vm.airdrop(payer.pubkey(), 10**9)
    vm.airdrop(seller, 10**7)
    ix = Instruction(program, message, [AccountMeta(payer.pubkey(), True, True),
                                        AccountMeta(seller, False, True), AccountMeta(Pubkey.default(), False, False)])
    tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    receipt = (str(result.err()) if failed else None, vm.get_account(payer.pubkey()), vm.get_account(seller),
               meta.inner_instructions(), meta.fee(), bytes(tx))
    return receipt, meta.compute_units_consumed()


@unittest.skipIf(LiteSVM is None, "solders required")
class RegisterVM(unittest.TestCase):
    def compare(self, images, cases):
        costs = [0, 0]
        for args, error, expected in cases:
            with self.subTest(message=args[0]):
                left, right = [execute(image, *args) for image in images]
                self.assertEqual(left[0], right[0])
                status, data = right[0][:2]
                if error:
                    self.assertIn(f"Custom({error})", status)
                else:
                    self.assertIsNone(status)
                self.assertEqual(data, expected)
                costs[0] += left[1]
                costs[1] += right[1]
        self.assertLess(len(images[1]), len(images[0]))
        self.assertLess(costs[1], costs[0])
        print("Register VM", self.id(), "bytes", *map(len, images), "CU", *costs)

    def test_relocate(self):
        images = [compile_program(ir.encode(RELOCATE), compact_math=True, register_alloc=flag)[0]
                  for flag in (False, True)]
        high = 2**64 - 1
        before = pack("<4Q", 100, 0, high-2, 2)
        cases = []
        for count, target, units, fee, error, after in (
                (0, 0, 900, 1, None, before),
                (8, 1, 9, 1, None, pack("<4Q", 0, 72, high-2, 30)),
                (8, 0, 9, 1, None, pack("<4Q", 72, 0, high-2, 30)),  # aliased bins
                (8, 1, 9, 2, 6200, before),  # insufficient after several transfers
                (2, 0, 1, high, 11, before),  # sum overflows before the balance guard
                (1, 2, 5, 1, 11, before),  # destination overflows after debit
                (1, 3, 5, 1, 13, before),
                (9, 1, 1, 1, 13, before)):
            cases.append(((pack("<BBBQQ", count, 0, target, units, fee), before), error, after))
        self.compare(images, cases)

    def test_swap(self):
        source = batch_swap()
        images = [bundle([(1, source)], **wire(source, 4), compact_math=True, outline=True, repeats=True,
                         register_alloc=flag) for flag in (False, True)]
        x, y = 1000000, 1700000
        before = pack("<8Q", x, y, 25, 10000, 0, 0, 0, 0)
        cases = []
        orders = b""
        for n in range(1, 9):
            amount = 200 * n
            fee = max(1, amount * 25 // 10000)
            paid = y * (amount - fee) // (x + amount - fee)
            used = (x * y - 1) // (y - paid) + 1 - x + fee
            x, y = x + used, y - paid
            orders += pack("<HH", amount, paid)
            msg = bytes([1, n]) + orders
            cases.append(((msg, before), None, pack("<8Q", x, y, 25, 10000, 0, 0, used, paid)))
            cases.append(((msg[:-2] + pack("<H", paid+1), before), 6003, before))
        self.compare(images, cases)

    def test_cpi(self):
        images = [compile_program(ir.encode(SETTLE), compact_math=True, register_alloc=flag)[0]
                  for flag in (False, True)]
        costs = [0, 0]
        for limit in (38, 37):
            left, right = [settle(im, pack("<3Q", 7, 5, limit)) for im in images]
            costs[0] += left[1]
            costs[1] += right[1]
            self.assertEqual(left[0], right[0])
            status, payer, seller, calls, fee, _ = right[0]
            if limit == 38:
                self.assertIsNone(status)
                self.assertEqual([ins.instruction().data for ins in calls[0]], [pack("<IQ", 2, 38)])
            else:
                self.assertIn("Custom(6100)", status)
                self.assertFalse(any(calls))
            sent = 38 if limit == 38 else 0
            self.assertEqual((payer.lamports, seller.lamports), (10**9 - fee - sent, 10**7 + sent))
        print("Register VM", self.id(), "bytes", *map(len, images), "CU", *costs)
