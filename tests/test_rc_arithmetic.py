"""Checked i128 and u128 must match integer math and preserve error order.

An earlier write must roll back on a later math or guard failure. Narrowing
in one native call must not affect other calls. Both compiler profiles must
produce the same signed transaction, account state, fee and status in LiteSVM.
"""
from collections import Counter
from importlib.util import find_spec
from itertools import chain, product
from random import Random
import unittest

from rb import ir
from rb.compiler import compile_program

if find_spec("solders") is not None:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
else:
    LiteSVM = None


I_MIN, I_MAX = -(1 << 127), (1 << 127) - 1
U_MAX = (1 << 128) - 1
INITIAL = bytes(range(101, 125))
PROFILE = dict(typed_ranges=True, register_alloc=True, compact_math=True)

SHIPPING = """program shipping
checked integers
input a:{kind} b:{kind} gate:u8
account record signer mut owned count:u64 tons:{kind}
record.count = 89
require gate != 1 else 431
record.tons = a {op} b
require gate != 2 else 432
accept
"""

FREIGHT = """program freight
checked integers
input a:u128 b:u128 gate:u8
account ledger signer mut owned count:u64 tons:u128
native fn bins(x:u128, y:u128) -> u128 = ((x - y) * (x + y)) / (y + 1)
ledger.count = 89
require a <= 4294967295 else 431
require b <= a else 433
ledger.tons = bins(a,b)
require gate != 2 else 432
accept
"""

DISTANCE = """program distance
checked integers
input a:i128 b:i128 gate:u8
account ledger signer mut owned count:u64 miles:i128
native fn shift(x:i128,y:i128) -> i128 = (x * 31337 + y) / 89
ledger.count = 89
if gate == 1
    require a <= 100000 else 431
    require b <= 256 else 433
    ledger.miles = shift(a,b)
else
    ledger.miles = shift(b,a)
end
require gate != 2 else 432
accept
"""


def word(value):
    return (value & U_MAX).to_bytes(16, "little")


def committed(value):
    return (89).to_bytes(8, "little") + word(value)


def quotient(x, y):
    """Truncate toward zero without any floating-point conversions."""
    magnitude = abs(x) // abs(y)
    return -magnitude if (x < 0) != (y < 0) else magnitude


def arithmetic(op, x, y):
    if op == "+":
        return x + y
    if op == "-":
        return x - y
    if op == "*":
        return x * y
    if y == 0 or (x == I_MIN and y == -1):
        return None  # Both division and remainder reject these operands.
    if op == "/":
        return quotient(x, y)
    if op == "%":
        return x - quotient(x, y) * y
    raise ValueError(op)


def shipping_cases(rng, kind, op):
    lo, hi = (0, U_MAX) if kind == "u128" else (I_MIN, I_MAX)
    edges = sorted({lo, lo + 1, max(lo, -1), 0, 1, 2, (1 << 63) - 1,
                    1 << 64, (1 << 64) + 1, hi - 1, hi})
    extra = ((rng.randint(lo, hi), rng.randint(lo, hi), g) for g in [0] * 24 + [1, 2, 2])
    for x, y, gate in chain(product(edges, edges, [0]), extra):
        value = arithmetic(op, x, y)
        if gate == 1:
            expected = 431
        elif value is None or not lo <= value <= hi:
            expected = 11
        elif gate == 2:
            expected = 432
        else:
            expected = committed(value)
        yield x, y, gate, expected


def freight_cases():
    edges = [0, 1, 2, 3, 99, (1 << 32) - 2, (1 << 32) - 1, 1 << 32,
             (1 << 64) - 1, 1 << 64, U_MAX]
    rng = Random(421997)
    extra = ((rng.getrandbits(32), rng.getrandbits(32)) for _ in range(40))
    for x, y in chain(product(edges, repeat=2), extra):
        for gate in (0, 2):
            if x >= 1 << 32:
                expected = 431
            elif y > x:
                expected = 433
            elif gate == 2:
                expected = 432
            else:
                # Independent identity. Both squares fit a word after the guards.
                expected = committed((x * x - y * y) // (y + 1))
            yield x, y, gate, expected


def distance_cases():
    edges = [I_MIN, -(1 << 64), -101, -1, 0, 1, 256, 100000, 1 << 64, I_MAX // 31337, I_MAX]
    for x, y, gate in product(edges, edges, [0, 1, 2]):
        a, b = (x, y) if gate == 1 else (y, x)
        scaled = a * 31337
        if gate == 1 and a > 100000:
            expected = 431
        elif gate == 1 and b > 256:
            expected = 433
        elif not (I_MIN <= scaled <= I_MAX and I_MIN <= scaled + b <= I_MAX):
            expected = 11
        elif gate == 2:
            expected = 432
        else:
            expected = committed(quotient(scaled + b, 89))
        yield x, y, gate, expected


@unittest.skipIf(LiteSVM is None, "solders required")
class CheckedWideTransactionEquivalence(unittest.TestCase):
    def execute(self, image, message):
        vm = LiteSVM()
        payer, state = [Keypair.from_seed(bytes([k]) * 32) for k in (33, 34)]
        program = Pubkey.from_bytes(bytes([35]) * 32)
        vm.add_program(program, image)
        vm.airdrop(payer.pubkey(), 10**9)
        vm.set_account(state.pubkey(), Account(10**8, INITIAL, program))
        ix = Instruction(program, message, [AccountMeta(state.pubkey(), True, True)])
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer, state],
                                              vm.latest_blockhash())
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        meta = result.meta() if failed else result
        account = vm.get_account(state.pubkey())
        self.assertFalse(any(meta.inner_instructions()))
        self.assertEqual((account.owner, account.lamports), (program, 10**8))
        self.assertEqual(vm.get_balance(payer.pubkey()), 10**9 - meta.fee())
        if failed:
            self.assertEqual(account.data, INITIAL)
        return str(result.err()) if failed else None, account.data, meta.fee(), bytes(tx)

    def replay(self, source, cases):
        blob = ir.encode(source)
        images = [compile_program(blob, **flags)[0] for flags in ({}, PROFILE)]
        totals = Counter()
        for x, y, gate, expected in cases:
            with self.subTest(x=x, y=y, gate=gate):
                message = word(x) + word(y) + bytes([gate])
                control, candidate = [self.execute(image, message) for image in images]
                self.assertEqual(control, candidate)
                status, data = candidate[:2]
                if isinstance(expected, int):
                    self.assertIsNotNone(status)
                    self.assertIn(f"Custom({expected})", status)
                    self.assertEqual(data, INITIAL)
                    totals[expected] += 1
                else:
                    self.assertEqual((status, data), (None, expected))
                    totals["ok"] += 1
        return totals

    def test_checked_operators_and_error_order(self):
        rng = Random(421997)
        totals = Counter()
        for kind in ("i128", "u128"):
            for op in "+-*/%":
                with self.subTest(kind=kind, op=op):
                    source = SHIPPING.format(kind=kind, op=op)
                    totals += self.replay(source, shipping_cases(rng, kind, op))
        self.assertEqual(totals, {"ok": 859, 11: 315, 431: 10, 432: 11})

    def test_native_call_after_two_unsigned_guards(self):
        self.assertEqual(self.replay(FREIGHT, freight_cases()),
                         {"ok": 49, 431: 88, 432: 49, 433: 136})

    def test_shared_native_call_with_signed_arguments(self):
        self.assertEqual(self.replay(DISTANCE, distance_cases()),
                         {"ok": 134, 11: 76, 431: 33, 432: 88, 433: 32})
