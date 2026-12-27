"""Frozen programs 41–49. See ADVANCED.md for upstream rules and local limits."""
from fractions import Fraction
from math import ceil
from struct import pack

from scale.matrix.model import Case, Program


U64 = 2**64 - 1
Q64 = 2**64
WAD = 10**18
LOCAL = "scale/matrix/advanced/"
SPL = "https://github.com/solana-labs/solana-program-library/blob/264ca72de06b0c2b45c0b15d298000fe3f82db2e/"


def wide(value, *, signed=False):
    return value.to_bytes(16, "little", signed=signed)


def rejected(label, data, before, code):
    return Case(label, data, before, before, code)


def transfers():
    for label, epoch, amount, rate, cap in (
        ("old epoch", 89, 401, 25, 21),
        ("activation inclusive", 90, 401, 50, 10),
        ("capped", 91, 100000, 50, 10),
        ("dust", 90, 1, 50, 10),
        ("zero", 90, 0, 50, 10),
        ("full width", 89, U64, 25, 21),
    ):
        charge = min(cap, ceil(Fraction(amount * rate, 10000)))
        header = pack("<QHQHQ", 90, 25, 21, 50, 10)
        before = header + pack("<3Q", U64, 8, 9)
        after = header + pack("<3Q", U64 - amount, 8 + amount - charge, 9 + charge)
        yield Case(label, pack("<3Q", epoch, amount, charge), before, after)
    yield rejected("fee mismatch", pack("<3Q", 90, 401, 2), before, 6401)
    yield rejected("overflow after debit", pack("<3Q", 90, 401, 3),
                   header + pack("<3Q", 500, U64, 0), 11)


def proposals():
    fmt = "<5QBBQ"
    close = pack("<QQ", 51, 8)
    for label, power, yes, deny, percent in (
        ("fractional threshold", 101, 50, 0, 50),
        ("passes at ceiling", 101, 51, 50, 50),
        ("deny ties", 100, 50, 50, 40),
        ("deny wins", 100, 45, 55, 45),
        ("entire supply", U64, U64, 0, 100),
    ):
        threshold = ceil(Fraction(power * percent, 100))
        result = 1 if 100 * yes >= power * percent and yes > deny else 2
        before = pack(fmt, 8, 50, power, yes, deny, percent, 0, 0)
        after = pack(fmt, 9, 50, power, yes, deny, percent, result, threshold)
        yield Case(label, close, before, after)
    yield rejected("deadline", pack("<QQ", 50, 8), before, 6412)
    yield rejected("old revision", pack("<QQ", 51, 7), before, 6410)
    yield rejected("overweight", close, pack(fmt, 8, 50, 91, 51, 41, 50, 0, 0), 6414)
    yield rejected("invalid percentage", close, pack(fmt, 8, 50, 90, 50, 40, 101, 0, 0), 6413)


def deposits():
    for label, stake, supply, amount, num, den in (
        ("bootstrap", 0, 0, 17, 0, 0),
        ("nonintegral price", 300, 200, 100, 1, 10),
        ("exact price", 300, 200, 150, 1, 10),
        ("round fee up", 1000, 900, 4, 1, 100),
        ("wide product", 2**62, 2**61, 2**60, 3, 100),
    ):
        shares = amount if not stake else int(Fraction(amount * supply, stake))
        fee = ceil(Fraction(shares * num, den)) if den else 0
        before = pack("<6Q", stake, supply, num, den, 0, 0)
        after = pack("<6Q", stake + amount, supply + shares, num, den, shares - fee, fee)
        yield Case(label, pack("<QQ", amount, shares - fee), before, after)
    yield rejected("late minimum", pack("<QQ", amount, shares - fee + 1), before, 6423)
    yield rejected("zero shares", pack("<QQ", 1, 0), before, 6422)
    yield rejected("invalid fee", pack("<QQ", 1, 0), pack("<6Q", 0, 0, 2, 1, 0, 0), 6421)


def dlmm():
    for label, index, mode, amount, rate, error in (
        ("inclusive", 0, 0, 19, 100000000, None),
        ("exclusive", 7, 1, 19, 100000000, None),
        ("zero rate", 4, 1, U64, 0, None),
        ("wide", 2, 0, U64, 99999999, None),
        ("invalid rate", 5, 0, 123, 100000001, 6000),
        ("invalid mode", 6, 2, 123, 0, 6001),
        ("past last record", 8, 0, 123, 0, 13),
    ):
        records = [pack("<BQQ", 1, rate if index == i else 100 + i, 900 + i)
                   for i in range(8)]
        before = b"".join(records)
        data = pack("<QBQ", index, mode, amount)
        if error is not None:
            yield rejected(label, data, before, error)
            continue
        share = Fraction(rate, 10**9)
        fee = ceil(amount * share / (1 - share if mode else 1))
        records[index] = pack("<BQQ", mode, rate, fee)
        yield Case(label, data, before, b"".join(records))


def reserves():
    def state(available, debt, supply, output):
        return pack("<Q", available) + wide(debt) + pack("<QQ", supply, output)

    for label, op, available, debt, supply, amount in (
        ("bootstrap", 0, 0, 0, 0, 99),
        ("fractional debt", 0, 500, 509 * WAD + 1, 935, 142),
        ("redeem", 1, 500, 509 * WAD + 1, 935, 142),
        ("full redeem", 1, 500000, 0, 500000, 500000),
        ("wide product", 0, 2**50, 2**50 * WAD, 2**50, 2**48),
    ):
        pool = available + Fraction(debt, WAD)
        rate = Fraction(int(supply * WAD / pool), WAD) if pool and supply else Fraction(1)
        output = int(amount / rate if op else amount * rate)
        before = state(available, debt, supply, 0)
        after = state(available - output if op else available + amount, debt,
                      supply - amount if op else supply + output, output)
        yield Case(label, pack("<BQ", op, amount), before, after)
    yield rejected("illiquid redemption", pack("<BQ", 1, 501), state(500, 500 * WAD, 1000, 0), 11)
    yield rejected("invalid operation", pack("<BQ", 2, 0), before, 13)


def swaps():
    def fee(amount, n, d):
        return max(1, amount * n // d) if n else 0

    for label, x, y, amount, rates in (
        ("without fees", 100, 200, 100, (0, 0, 0, 0)),
        ("minimum fees", 1000, 1000, 10, (1, 100, 1, 200)),
        ("both fees", 1000000, 1700000, 100001, (25, 10000, 5, 10000)),
        ("wide product", 2**50, 2**51, 2**42, (0, 0, 0, 0)),
    ):
        before = pack("<8Q", x, y, *rates, 0, 0)
        charges = fee(amount, *rates[:2]) + fee(amount, *rates[2:])
        paid = y * (amount - charges) // (x + amount - charges)
        new_x = ceil(Fraction(x * y, y - paid)) + charges
        after = pack("<8Q", new_x, y - paid, *rates, new_x - x, paid)
        yield Case(label, pack("<QQ", amount, paid), before, after)
        yield rejected(label + " slippage", pack("<QQ", amount, paid + 1), before, 6003)
    yield rejected("fees consume input", pack("<QQ", 2, 0),
                   pack("<8Q", 100, 200, 1, 1000, 1, 2000, 0, 0), 6001)


def whirlpool():
    def quote(a, b, up, limit):
        return wide(a) + wide(b) + pack("<BQ", up, limit)

    for label, liquidity, a, b, up in (
        ("exact", 500, Q64, 3 * Q64, 1),
        ("lower round", 123, Q64, Q64 + Q64 // 2, 0),
        ("upper round", 123, Q64, Q64 + Q64 // 2, 1),
        ("reverse", 123, Q64 + Q64 // 2, Q64, 1),
        ("zero span", 99, Q64, Q64, 1),
        ("full quotient", U64, Q64, 2 * Q64, 1),
    ):
        amount = Fraction(liquidity * abs(a - b), Q64)
        result = ceil(amount) if up else int(amount)
        before = wide(liquidity) + pack("<QQ", 0, 4)
        after = wide(liquidity) + pack("<QQ", result, 5)
        yield Case(label, quote(a, b, up, result), before, after)
    yield rejected("quote cap", quote(a, b, 1, U64 - 1), before, 6431)
    yield rejected("wide overflow", quote(Q64, 3 * Q64, 1, U64), before, 11)
    yield rejected("invalid rounding", quote(a, b, 2, 0), before, 6430)


def matches():
    def state(prices, quantities, filled=0, cost=0):
        return pack("<4Q", 100, 5, filled, cost) + b"".join(
            pack("<QQ", price, qty) for price, qty in zip(prices, quantities))

    prices, quantities = [2, 3, 3, 6], [4, 2, 5, 1]
    before = state(prices, quantities)
    for label, limit, lots in (("partial first", 2, 2), ("tie order", 3, 7),
                               ("limit", 3, 12), ("clear book", 9, 12)):
        # Expand tiny fixtures to one entry per lot to avoid mirroring the fill loop.
        asks = [i for i, n in enumerate(quantities) for _ in range(n) if prices[i] <= limit]
        fills = asks[:lots]
        cost = 5 * sum(prices[i] for i in fills)
        after = state(prices, [n - fills.count(i) for i, n in enumerate(quantities)],
                      100 * len(fills), cost)
        yield Case(label, pack("<4Q", limit, lots, len(fills), cost), before, after)
    yield rejected("late price inversion", pack("<4Q", 3, 7, 7, 500),
                   state([2, 3, 3, 2], quantities), 6442)
    yield rejected("insufficient depth", pack("<4Q", 3, 12, 12, 500), before, 6443)
    yield rejected("one below budget", pack("<4Q", 9, 12, 12, cost - 1), before, 6444)


def margins():
    def state(rows, slot, cash, equity=0, margin=0):
        return (pack("<Qq", slot, cash) + wide(equity, signed=True) + wide(margin) +
                b"".join(pack("<qQqH", *row) for row in rows))

    rows = [(7, 40, 13, 1000), (-9, 50, -6, 800), (5, 30, -5, 200)]
    marks = [45, 55, 29]
    data = pack("<4Q", 20, *marks)
    total = sum((p - base) * qty - funding for p, (qty, base, funding, _) in zip(marks, rows))
    margin = sum(ceil(Fraction(abs(qty) * p * bps, 10000))
                 for p, (qty, _, _, bps) in zip(marks, rows))
    reset = [(qty, price, 0, bps) for qty, price, _, bps in rows]
    for label, cash in (("liquid", 1000), ("at maintenance", margin - total)):
        yield Case(label, data, state(rows, 19, cash), state(reset, 20, cash, cash + total, margin))
    before = state(rows, 19, margin - total - 1)
    yield rejected("under maintenance", data, before, 6453)
    yield rejected("stale slot", pack("<4Q", 19, *marks), before, 6450)
    yield rejected("last price zero", pack("<4Q", 20, 45, 55, 0), before, 6451)
    bad = rows[:2] + [(5, 30, -5, 10001)]
    yield rejected("invalid last rate", data, state(bad, 19, 1000), 6452)


def programs():
    yield Program(41, "Token-2022 transfer fees", LOCAL + "transfer_fee.root",
                  "Epoch fee and capped withholding model", tuple(transfers()),
                  "https://github.com/solana-program/token-2022/blob/23050008d15d60009e59f751df398b20ee801fa8/interface/src/extension/transfer_fee/mod.rs")
    yield Program(42, "SPL Governance vote", LOCAL + "governance.root",
                  "Single-choice threshold finalization model", tuple(proposals()),
                  SPL + "governance/program/src/state/proposal.rs")
    yield Program(43, "SPL Stake Pool deposit", LOCAL + "stake_pool.root",
                  "Deposit shares and manager fee model", tuple(deposits()),
                  "https://github.com/solana-program/stake-pool/blob/5492b68b37a10a13c7c662f0cc819048514ecb62/program/src/state.rs")
    yield Program(44, "Meteora DLMM fees", "scale/dlmm_fees.root",
                  "Packed fee calculation with rate supplied", tuple(dlmm()),
                  "https://github.com/MeteoraAg/dlmm-sdk/blob/97d92d8cc7c65e95bef299f022f5fbb56dc8cb51/ts-client/src/dlmm/helpers/fee.ts")
    yield Program(45, "SPL Token Lending", "scale/reserve.root",
                  "Reserve collateral conversion kernel", tuple(reserves()),
                  SPL + "token-lending/program/src/state/reserve.rs")
    yield Program(46, "SPL Token Swap", "scale/swap.root",
                  "Two-fee constant-product kernel", tuple(swaps()),
                  SPL + "token-swap/program/src/curve/constant_product.rs")
    yield Program(47, "Orca Whirlpools", LOCAL + "whirlpool_b.root",
                  "Concentrated liquidity token B delta kernel", tuple(whirlpool()),
                  "https://github.com/orca-so/whirlpools/blob/044d08286c12eff1948b78f8cb692bb9e05ebdcd/programs/whirlpool/src/math/token_math.rs")
    yield Program(48, "OpenBook-inspired fills", LOCAL + "orderbook.root",
                  "Four sorted ask levels in a local book", tuple(matches()),
                  "https://github.com/openbook-dex/openbook-v2/blob/f3e17421e675b083b584867594bf3cf4f675d156/programs/openbook-v2/src/state/orderbook/book.rs")
    yield Program(49, "Portfolio stress", LOCAL + "margin.root",
                  "Three signed exposures and maintenance model", tuple(margins()))
