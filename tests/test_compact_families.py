"""Independent VM arithmetic, bounded sensor messages and SPL swap adapter."""
from pathlib import Path
from importlib.util import find_spec
from random import Random
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from tools.check_bundle import check_bundle

try:
    from solders.account import Account
    from solders.instruction import Instruction, AccountMeta
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


SENSOR = """program readings
checked integers
input tag:u8 count:u8 samples:u8[16]
account meter signer mut owned prefix sum:u64
var total:u64 = 0
let n:u64 = u64(count)
for i in 0..n limit 8
    total = total + u64(samples[2*i]) + 256 * u64(samples[2*i+1])
done
meter.sum = total
store64(tail(meter), 0, total / u64(count))
accept
"""
FIXED = """program clear
checked integers
input tag:u8
account meter signer mut owned prefix sum:u64
meter.sum = 0
accept
"""


def wire(text, stride=2, minimum=1):
    return dict(decode_first=True, wire_variants=True,
                counted_inputs={text: ("count", "samples", stride, minimum)})


def execute(image, message, initial):
    vm = LiteSVM()
    payer, state = [Keypair.from_seed(bytes([k]) * 32) for k in (33, 34)]
    program = Pubkey.from_bytes(bytes([35]) * 32)
    vm.add_program(program, image)
    vm.airdrop(payer.pubkey(), 10**9)
    vm.set_account(state.pubkey(), Account(10**8, initial, program))
    ix = Instruction(program, message, [AccountMeta(state.pubkey(), True, True)])
    tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer, state], vm.latest_blockhash())
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    account = vm.get_account(state.pubkey())
    assert not any(meta.inner_instructions())
    assert account.owner == program and account.lamports == 10**8
    assert vm.get_balance(payer.pubkey()) == 10**9 - meta.fee()
    if failed:
        assert account.data == initial
    return (str(result.err()) if failed else None, account.data, meta.fee(), bytes(tx)), meta.compute_units_consumed()


def word(n, bits=128):
    return (n % (1 << bits)).to_bytes(bits // 8, "little")


class Policies(unittest.TestCase):
    def test_rejected_layouts(self):
        for policy in (("count", "samples", 0, 1), ("tag", "samples", 2, 1),
                       ("count", "samples", 3, 1), ("count", "samples", 2, 9),
                       ("count", "absent", 2, 0), ("count", "samples", True, 0)):
            with self.assertRaises(ValueError):
                bundle([(1, SENSOR)], decode_first=True, wire_variants=True,
                       counted_inputs={SENSOR: policy})
        for src in (SENSOR.replace("count:u8", "count:u16"),
                    SENSOR.replace("samples:u8[16]", "samples:u8[16] extra:u8")):
            with self.assertRaises(ValueError):
                bundle([(1, src)], **wire(src))
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            bundle([(1, SENSOR), (1, FIXED.replace("tag:u8", "tag:u8 x:u8 y:u16"))], **wire(SENSOR))
        with self.assertRaises(ValueError):
            bundle([(1, SENSOR)], counted_inputs=wire(SENSOR)["counted_inputs"])
        with self.assertRaises(ValueError):
            bundle([(1, FIXED)], **wire(SENSOR))
        with self.assertRaises(ValueError):
            bundle([(1, FIXED)], compact_math=1)
        with self.assertRaises(ValueError):
            compile_program(ir.encode(FIXED), compact_math=1)


@unittest.skipIf(LiteSVM is None, "solders required")
class CompactFamilies(unittest.TestCase):
    def test_sensor_bounds_and_linked_stores(self):
        routes = [(7, SENSOR), (7, FIXED)]
        before = bytes([123]) * 16
        for compact in (False, True):
            opts = dict(**wire(SENSOR), compact_math=compact, long_dispatch=compact, match_by_content=compact,
                        outline=compact, repeats=compact)
            image = bundle(routes, **opts)
            if find_spec("z3"):
                self.assertEqual(len(check_bundle(routes, image, **opts)["handlers"][0]["sites"]), 1)
            self.assertEqual(execute(image, b"\x07", before)[0][1], bytes(8) + before[8:])
            for n in range(1, 9):
                readings = [3210 + j for j in range(n)]
                msg = pack(f"<BB{n}H", 7, n, *readings)
                result, _ = execute(image, msg, before)
                self.assertIsNone(result[0])
                self.assertEqual(result[1], pack("<QQ", sum(readings), sum(readings) // n))
                for bad in (msg[:-1], msg + b"x", msg + b"xx", bytes([7, n-1]) + msg[2:]):
                    self.assertIn("Custom(8)", execute(image, bad, before)[0][0])
        # Within static capacity, but touches the byte just beyond the message.
        bad = SENSOR.replace("meter.sum = total", "meter.sum = u64(samples[u64(count)*2])")
        image = bundle([(7, bad)], **wire(bad))
        self.assertIn("Custom(13)", execute(image, bytes([7, 1, 5, 8]), before)[0][0])
        # Empty arrays are allowed only on explicit request. An access
        # at index zero must still fail before touching the program ID.
        empty = SENSOR.replace("total / u64(count)", "total")
        for read in (False, True):
            text = empty.replace("meter.sum = total", "meter.sum = u64(samples[0])") if read else empty
            image = bundle([(7, text)], **wire(text, minimum=0))
            got = execute(image, bytes([7, 0]), before)[0]
            if read:
                self.assertIn("Custom(13)", got[0])
            else:
                self.assertIsNone(got[0])
                self.assertEqual(got[1], bytes(16))

    def test_wide_results(self):
        rng = Random(137)
        for kind in ("u128", "i128"):
            for d in (1, 2, 10000, 2**32-1, 2**32, 2**32+1, 10**12,
                      2**48, 2**48+1, 2**64, 2**64+1):
                text = f"""program ratio
checked integers
input x:{kind}
account state signer mut owned q:{kind} r:{kind}
let n:{kind} = x
state.q = n / {d}
state.r = n % {d}
accept
"""
                blob = ir.encode(text)
                prior = compile_program(blob)[0]
                small = compile_program(blob, compact_math=True)[0]
                self.assertLessEqual(len(small), len(prior))
                bound = 1 << (127 if kind == "i128" else 128)
                values = [0, 1, d-1, d, d+1, bound-1, rng.randrange(bound)]
                if kind == "i128":
                    values += [-bound, -1, -d-1, -rng.randrange(bound)]
                for value in values:
                    with self.subTest(kind=kind, d=d, value=value):
                        base = execute(prior, word(value), bytes(32))[0]
                        actual = execute(small, word(value), bytes(32))[0]
                        q = (abs(value) // d) * (-1 if value < 0 else 1)
                        self.assertIsNone(actual[0])
                        self.assertEqual(actual[1], word(q) + word(value-q*d))
                        self.assertEqual(actual, base)

    def test_scalar_boundaries_and_failures(self):
        maximum = 2**64 - 1
        for expr, values in (
                ("x * 10000", [maximum // 10000, maximum // 10000 + 1]),
                ("x * 4294967296", [2**32-1, 2**32]),
                ("x + 2147483648", [maximum-2**31, maximum-2**31+1]),
                ("x - 2147483647", [2**31-1, 2**31-2]),
                ("(x + 1) * 0", [0, maximum]),
                ("(x % 4294967296) * (x / 4294967296)", [0, maximum]),
                ("(x % 4294967297) * (x % 4294967297)", [2, 2**32]),
                ("10 / x", [10, 0])):
            source = f"""program scalar
checked integers
input x:u64
account state signer mut owned result:u64
state.result = {expr}
accept
"""
            for optimize in (False, True):
                images = [compile_program(ir.encode(source), optimize, compact_math=m)[0] for m in (False, True)]
                for value in values:
                    args = word(value, 64), bytes([251])*8
                    self.assertEqual(*(execute(im, *args)[0] for im in images))

    def test_counted_constant_product_swaps(self):
        # Reuse the existing SPL Token Swap curve, with a local batch ABI.
        source = (Path(ir.__file__).parents[1] / "scale/swap.root").read_text()
        source = source.replace("input amount:u64 minimum:u64", "input tag:u8 count:u8 samples:u8[32]")
        head, body = source.split("require amount > 0")
        batch = head + """let length:u64 = u64(count)
for i in 0..length limit 8
let amount:u64 = u64(samples[4*i]) + 256 * u64(samples[4*i+1])
let minimum:u64 = u64(samples[4*i+2]) + 256 * u64(samples[4*i+3])
require amount > 0""" + body.replace("accept", "done\naccept")
        routes = [(1, batch)]
        opts = wire(batch, 4)
        original = bundle(routes, **opts)
        optimized = bundle(routes, **opts, compact_math=True, outline=True, repeats=True)
        self.assertLess(len(optimized), len(original))
        costs = [0, 0]
        for n in range(1, 9):
            x, y, bps = 1000000, 1700000, 25
            before = pack("<8Q", x, y, bps, 10000, 0, 0, 0, 0)
            msg = bytes([1, n])
            for j in range(n):
                amount = 1000 + 13*j
                fee = max(1, amount * bps // 10000)
                paid = y * (amount - fee) // (x + amount - fee)
                used = (x * y - 1) // (y - paid) + 1 - x + fee
                x, y = x + used, y - paid
                msg += pack("<HH", amount, paid)
            for late in (False, True):
                data = msg[:-2] + pack("<H", paid + 1) if late else msg
                left, right = [execute(image, data, before) for image in (original, optimized)]
                self.assertEqual(left[0], right[0])
                if late:
                    self.assertIn("Custom(6003)", right[0][0])
                else:
                    self.assertIsNone(right[0][0])
                    self.assertEqual(right[0][1], pack("<8Q", x, y, bps, 10000, 0, 0, used, paid))
                    costs[0] += left[1]
                    costs[1] += right[1]
        self.assertLess(costs[1], costs[0])
        print("Counted swap", len(original), len(optimized), *costs)
