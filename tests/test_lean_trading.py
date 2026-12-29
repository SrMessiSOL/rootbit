"""Check the independent arithmetic and state oracle for trade diagnostics."""
from dataclasses import dataclass
from importlib.util import find_spec
from struct import pack, unpack_from
import unittest

from scale.matrix import lean_trading as trading


@dataclass(frozen=True)
class Pair:
    keys: tuple = tuple(range(7))
    data: bytes = b""


class TradeSchedule(unittest.TestCase):
    def test_rounding_and_progression(self):
        self.assertEqual(trading.margins(26), (1, 1))
        self.assertEqual(trading.margins(27), (1, 2))
        self.assertEqual(trading.margins(125), (1, 5))
        self.assertEqual(trading.margins(126), (2, 5))
        cases = list(trading.rounds(Pair()))
        self.assertEqual(len(cases), 48)
        self.assertEqual(sum(r[-1] is None for r in cases), 24)
        self.assertEqual(sum(r[-1] == 1 for r in cases), 16)
        self.assertEqual(sum(r[-1] == 4 for r in cases), 8)
        for q, cash, short, calls, failure in cases:
            with self.subTest(q=q, cash=cash, short=short, n=len(calls)):
                self.assertEqual(cash, sum(-(-k * 38 // 1000) for k in (q, q+1)))
                self.assertEqual(bool(short), failure == 1)
                self.assertEqual(calls[1].data, pack("<BBBQQBBQQ", 11, 0, 0, q-1, 0, 0, 0, q, 0))
                for call in calls[2:]:
                    self.assertEqual(call.keys, (0, 2, 1, 4, 3, 5, 6))
                    self.assertEqual(call.data[1:3], b"\1\1")
                    self.assertEqual(call.data[19:21], b"\1\1")
                if len(calls) == 5:
                    self.assertEqual(calls[-2], calls[-1])

    def test_reference_is_required(self):
        with self.assertRaisesRegex(ValueError, "Lean reference"):
            trading.measure([], None, b"", b"bogus")


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM account types")
class TradeRecords(unittest.TestCase):
    def setUp(self):
        from solders.account import Account
        from solders.pubkey import Pubkey
        self.portfolios = [bytes([i])*32 for i in (10, 11)]
        self.markets = [bytes([i])*32 for i in range(1, 10)]
        self.initial = {k: Account(10**8, b"PFLO" + bytes(900), Pubkey.default()) for k in self.portfolios}
        for key in self.markets:
            self.initial[key] = Account(10**8, b"MKTP" + bytes(452), Pubkey.default())

    def test_full_book_and_untouched_bytes(self):
        initial = trading.collateral(self.initial, self.portfolios, 10_000)
        after = trading.opening(initial, self.portfolios, self.markets, 8, True)
        for side, key in enumerate(self.portfolios, 1):
            self.assertEqual(initial[key].data[112:], bytes(792))
            self.assertEqual(after[key].data[:104], initial[key].data[:104])
            self.assertEqual(after[key].data[72:104], bytes([side])*32)
            data = after[key].data
            self.assertEqual(unpack_from("<4Q", data, 104), (9976, 24, 24, 116))
            self.assertEqual(unpack_from("<BB6xQ32s6Q", data, 808),
                             (1, side, 8, self.markets[7], 125, 1 << 62, 0, 1, 5, 1))
        for pos, key in enumerate(self.markets[:8]):
            before, data = initial[key].data, after[key].data
            self.assertEqual(data[:320] + data[360:], before[:320] + before[360:])
            qty = 1125 if pos < 2 else 125
            self.assertEqual(unpack_from("<5Q", data, 320), (qty, qty, qty, qty, 2))
        self.assertEqual(after[self.markets[8]], initial[self.markets[8]])
        with self.assertRaisesRegex(ValueError, "positions"):
            trading.opening(initial, self.portfolios, self.markets, 9, False)

    def test_missing_one_unit_and_dormant_slots(self):
        state = trading.collateral(self.initial, self.portfolios, 10)
        after = trading.opening(state, self.portfolios, self.markets, 2, False)
        for key in self.portfolios:
            self.assertEqual(after[key].data[328:], bytes(576))
        for key in self.markets[2:]:
            self.assertEqual(after[key], state[key])
        for side in (1, 2):
            too_short = trading.collateral(self.initial, self.portfolios, 10, side)
            with self.assertRaisesRegex(ValueError, "unfunded"):
                trading.opening(too_short, self.portfolios, self.markets, 2, False)
