"""Independent integer, sequence and packed-state oracles for contracts 21–40."""
from itertools import permutations
from struct import pack

from scale.matrix.model import Case, Program


MAX = 2**64 - 1
TOKEN = "https://solana.com/developers/docs/tokens/basics/"
EXISTING = {"royalty", "sensor_batch", "ledger_batch", "risk_window", "rate_limit", "timelock"}


def workload(number, name, stem, scope, cases, source=""):
    prefix = "scale/" if stem in EXISTING else "scale/matrix/medium/"
    return Program(number, name, prefix + stem + ".root", scope, tuple(cases), source)


def expect(label, data, before, result):
    """An integer is the exact custom error for a fully reverted transaction."""
    if isinstance(result, int):
        return Case(label, data, before, before, result)
    return Case(label, data, before, result)


def fixed(message_format, state_format, before, vectors):
    state = pack("<" + state_format, *before)
    for label, args, result in vectors:
        after = result if isinstance(result, int) else pack("<" + state_format, *result)
        yield expect(label, pack("<" + message_format, *args), state, after)


def royalties():
    for name, amount, bps in (
        ("fraction", 175, 125), ("full", MAX, 10000), ("zero", 2**127, 0),
        ("bad rate first", 2**128-1, 10001), ("wide overflow", 2**127, 2),
        ("narrow overflow", MAX+1, 10000),
    ):
        value = amount * bps
        whole, fraction = divmod(value, 10000)
        after = 31 if bps > 10000 else 11 if value >= 2**128 or whole > MAX else pack("<QH", whole, fraction)
        yield expect(name, amount.to_bytes(16, "little") + pack("<H", bps), b"\xab"*10, after)


def vesting():
    for start, finish, total, prior, slot in (
        (8, 20, 100, 10, 11), (8, 20, 100, 25, 11), (8, 20, 100, 80, 20),
        (8, 20, 100, 0, 7), (9, 9, 100, 0, 8), (0, MAX, MAX, 0, MAX-1),
    ):
        before = pack("<5Q", start, finish, total, prior, 77)
        if finish <= start:
            result = 6225
        elif slot < start:
            result = 6226
        else:
            accrued = min(total, total * (slot-start) // (finish-start))
            result = 6227 if accrued <= prior else pack("<5Q", start, finish, total, accrued, accrued-prior)
        yield expect(f"{start}-{finish} prior={prior} slot={slot}", pack("<Q", slot), before, result)


def twap():
    def encode(start, slot, price, integral, mean):
        return pack("<3Q", start, slot, price) + integral.to_bytes(16, "little") + pack("<Q", mean)

    for name, start, last, price, integral, now in (
        ("history", 5, 8, 99, 31, 10), ("same slot", 5, 8, 99, 31, 8),
        ("bad anchor", 9, 8, 99, 0, 10), ("wide", 0, 0, MAX, 0, MAX),
        ("accumulator overflow", 0, 1, 7, 2**128-1, 2),
    ):
        total = integral + price * (now-last)
        result = (6228 if start > last else 6229 if now <= last else 11 if total >= 2**128
                  else encode(start, now, 50, total, total // (now-start)))
        yield expect(name, pack("<QQ", now, 50), encode(start, last, price, integral, 0), result)


def medians():
    for feeds in (*permutations([100, 105, 110]), (2, 2, 3), (0, 1, 2), (100, 111, 103)):
        low, mid, high = sorted(feeds)
        after = 6234 if low == 0 else 6235 if high-low > 10 else pack("<3Q", 10, mid, high-low)
        yield expect(str(feeds), pack("<3Q", *feeds), pack("<3Q", 10, 77, 1), after)


def calibration():
    xs = [0, 7, 19, 44, 8, 2**32-1]
    for start, stop, step in [(0, 5, 255), (1, 3, 1), (6, 6, 1), (3, 7, 1), (0, 6, 2)]:
        ys = xs.copy()
        ys[start:stop] = [x+step for x in xs[start:stop]]
        result = 13 if stop > len(xs) else 11 if max(ys) >= 2**32 else pack("<6I", *ys)
        yield expect(f"{start}-{stop}", pack("<QQB", start, stop, step), pack("<6I", *xs), result)


def ledger():
    def encode(n, xs):
        return pack("<Q", n) + b"".join(x.to_bytes(16, "little", signed=True) for x in xs)

    for n, idx, delta in [(3, 0, 1), (3, 1, 1), (4, 3, -1), (3, 3, 0), (3, 2, -1)]:
        xs = [MAX, 2**127-1, -(2**127), 0]
        before = encode(n, xs)
        xs[idx] += delta
        result = 13 if idx >= n else 11 if not -(2**127) <= xs[idx] < 2**127 else encode(n, xs)
        yield expect(f"{idx} delta={delta}", pack("<qQ", delta, idx), before, result)


def payroll():
    hours = [2, 1, 3, 4]
    for start, stop, pool in [(0, 4, 100), (1, 3, 50), (0, 4, 99), (3, 3, 10), (1, 5, 20)]:
        payouts = [10 * h if start <= i < stop else 0 for i, h in enumerate(hours)]
        remaining = pool - sum(payouts)
        result = (6236 if start >= stop else 13 if stop > len(hours) else 6237 if remaining < 0
                  else pack("<QH4Q", remaining, 10, *(p+1 for p in payouts)))
        yield expect(f"{start}-{stop} pool={pool}", pack("<QQ4H", start, stop, *hours),
                     pack("<QH4Q", pool, 10, 1, 1, 1, 1), result)


def fifo():
    slots = [12, 5, 6, 99, 77, 55]
    for count, take in [(3, 1), (3, 3), (6, 2), (0, 1), (3, 0), (7, 1)]:
        # A logical truncate preserves the bytes of inactive entries.
        kept = slots[take:count]
        result = (13 if count > 6 else 6238 if not take else 6239 if take > count
                  else pack("<Q6IQ", len(kept), *kept, *slots[len(kept):], 7+sum(slots[:take])))
        yield expect(f"{count} take={take}", pack("<Q", take), pack("<Q6IQ", count, *slots, 7), result)


def depot():
    stock = [5, 20, 40, 9]
    sizes = [20, 4, 2, 1]

    def encode(units, reserved):
        return b"".join(pack("<IH", x, w) for x, w in zip(units, sizes, strict=True)) + pack("<Q", reserved)

    for req, limit in [([1, 3, 2, 4], 40), (stock, 1000), ([1, 3, 2, 10], 40), ([1, 3, 2, 4], 39)]:
        new = [x-r for x, r in zip(stock, req, strict=True)]
        volume = sum(a*b for a, b in zip(req, sizes, strict=True))
        result = 6240 if min(new) < 0 else 6241 if volume > limit else encode(new, 8+volume)
        yield expect(f"{req} limit={limit}", pack("<4IQ", *req, limit), encode(stock, 8), result)


def risk():
    values = [-5, 10, 17, -1] + [32767]*8
    for start, stop, bias in [(0, 4, 7), (2, 3, -1), (1, 1, 0), (0, 5, 7), (0, 2, 2**62)]:
        total = 3 * sum(values[start:stop]) + (stop-start) * bias
        def encode(v):
            return pack("<iqqQ12h", 3, bias, v, 4, *values)
        result = 13 if stop > 4 else 11 if total >= 2**63 else encode(total)
        yield expect(f"{start}-{stop} bias={bias}", pack("<QQ", start, stop), encode(17), result)


def buckets():
    def encode(t, units, carry, calls, fraction):
        return pack("<qB4QB4Q", t, 0, 7, 4, units, carry, 1, 3, 10, calls, fraction)

    for now, amount in [(11, 3), (10, 1), (15, 7), (100, 2), (12, 7), (11, 0)]:
        elapsed = now - 10
        added, carry = divmod(7*elapsed + 2, 4)
        calls, fraction = divmod(3*elapsed + 4, 10)
        units = min(7, 3 + added)
        calls = min(3, calls)
        result = (6002 if not amount else 6000 if units < amount or not calls
                  else encode(now, units-amount, carry if units < 7 else 0, calls-1, fraction if calls < 3 else 0))
        yield expect(f"{now} amount={amount}", pack("<qQ", now, amount), encode(10, 3, 2, 0, 4), result)


def timelock():
    wire, layout = "BqQqQQ", "qQQBqBQqQQ"
    created = (7, 1, 100, 1, 5, 0, 74, 0, 8, 0)
    yield from fixed(wire, layout, (7, 0, 100, 0, 0, 0, 0, 0, 0, 0), [
        ("schedule", (0, -2, 74, 0, 8, 0), created),
        ("delay cap", (1, 0, 0, 2592001, 0, 0), 6000),
    ])
    yield from fixed(wire, layout, created, [
        ("release at deadline", (2, 5, 0, 0, 8, 26), (7, 1, 26, 0, 5, 0, 74, 0, 8, 74)),
        ("cancel", (3, 0, 0, 0, 0, 0), (7, 1, 100, 0, 5, 0, 74, 0, 8, 0)),
        ("early", (2, 4, 0, 0, 8, 0), 6001),
        ("wrong recipient", (2, 5, 0, 0, 9, 0), 6002),
        ("below floor", (2, 5, 0, 0, 8, 27), 6003),
    ])
    yield from fixed(wire, layout, (*created[:-1], MAX), [
        ("receipt overflow", (2, 5, 0, 0, 8, 26), 11),
    ])


def programs():
    yield workload(21, "SPL TransferChecked", "transfer_checked", "Local mint and precision model", [
        *fixed("QB", "QQBQQ", (1, 1, 6, 12, 5), [
            ("partial", (2, 6), (1, 1, 6, 10, 7)),
            ("full", (12, 6), (1, 1, 6, 0, 17)),
            ("decimals before funds", (13, 5), 6202),
            ("insufficient", (13, 6), 6203),
        ]),
        *fixed("QB", "QQBQQ", (1, 2, 6, 12, 5), [("other mint", (2, 6), 6201)]),
        *fixed("QB", "QQBQQ", (1, 1, 6, 12, MAX), [("credit overflow", (1, 6), 11)]),
    ], TOKEN+"transfer-tokens")
    yield workload(22, "SPL BurnChecked", "burn_checked", "Local mint supply model", [
        *fixed("QQB", "QBQQ", (1, 6, 15, 20), [
            ("partial", (1, 11, 6), (1, 6, 4, 9)),
            ("full balance", (1, 15, 6), (1, 6, 0, 5)),
            ("other mint", (2, 2, 6), 6204),
            ("wrong decimals", (1, 1, 5), 6205),
            ("insufficient", (1, 16, 6), 6206),
        ]),
        *fixed("QQB", "QBQQ", (1, 6, 15, 14), [("inconsistent supply", (1, 15, 6), 6207)]),
    ], TOKEN+"burn-tokens")
    yield workload(23, "Ascending auction", "auction", "Closing slot, bid increment and refund",
                   fixed("3Q", "5Q", (9, 3, 4, 77, 11), [
                       ("minimum", (8, 1, 80), (9, 3, 1, 80, 88)),
                       ("new high", (1, 3, 800), (9, 3, 3, 800, 88)),
                       ("closed", (9, 1, 100), 6210),
                       ("underbid", (8, 1, 79), 6212),
                   ]))
    yield workload(24, "Lot sale", "lot_sale", "Mixed-width price and inventory",
                   fixed("HQ", "HIQQ", (20, 17, 80, 100), [
                       ("one lot", (1, 340), (20, 17, 60, 440)),
                       ("last lot", (4, 1360), (20, 17, 0, 1460)),
                       ("empty", (0, 0), 6213),
                       ("above inventory", (5, 1700), 6215),
                       ("stale quote", (2, 679), 6216),
                   ]))
    yield workload(25, "Royalty settlement", "royalty", "Wide product and remainder", royalties())
    yield workload(26, "Limit fill", "limit_fill", "Single order capped execution",
                   fixed("2Q", "4Q", (10, 9, 2, 80), [
                       ("partial", (11, 2), (10, 7, 4, 102)),
                       ("cap", (10, MAX), (10, 0, 11, 170)),
                       ("under floor", (9, 2), 6217),
                       ("zero request", (10, 0), 6218),
                       ("product overflow", (MAX, 2), 11),
                   ]))
    yield workload(27, "Price observation", "price_window", "Freshness and confidence width",
                   fixed("4Q", "IHQQ", (4, 200, 10, 50), [
                       ("at limits", (15, 11, 100, 2), (4, 200, 11, 100)),
                       ("wide product", (12, 12, MAX, 15), (4, 200, 12, MAX)),
                       ("future", (13, 14, 100, 0), 6220),
                       ("stale", (16, 11, 100, 0), 6222),
                       ("uncertain", (11, 11, 100, 3), 6224),
                   ]))
    yield workload(28, "Linear vesting", "vesting", "Incremental release at slot boundaries", vesting())
    yield workload(29, "Time-weighted price", "twap", "Time integral and rounded mean", twap())
    yield workload(30, "Staking epoch", "stake_epoch", "Pro rata reward with fractional carry",
                   fixed("2Q", "5Q", (17, 100, 8, 19, 3), [
                       ("carry", (9, 2), (17, 100, 9, 30, 16)),
                       ("whole weight", (20, 17), (17, 100, 20, 119, 3)),
                       ("repeated epoch", (8, 17), 6230),
                       ("empty stake", (9, 0), 6231),
                       ("above total", (9, 18), 6232),
                   ]))
    yield workload(31, "Rolling inventory", "rolling", "Indexed replacement and cursor wrap", [
        *fixed("H", "BI4H", (3, 10, 1, 2, 3, 4), [
            ("wrap", (7,), (0, 13, 1, 2, 3, 7)),
            ("replace with zero", (0,), (0, 6, 1, 2, 3, 0)),
        ]),
        *fixed("H", "BI4H", (4, 10, 1, 2, 3, 4), [("bad cursor", (7,), 6233)]),
        *fixed("H", "BI4H", (2, 1, 1, 2, 3, 4), [("bad sum", (7,), 11)]),
    ])
    yield workload(32, "Median oracle", "median", "Three prices and spread cap", medians())
    yield workload(33, "Batch calibration", "sensor_batch", "Nested record and mutable slice", calibration())
    yield workload(34, "Signed ledger", "ledger_batch", "Logical array of i128 balances", ledger())
    yield workload(35, "Payroll", "payroll", "Paired input and destination slices", payroll())
    yield workload(36, "FIFO dispatch", "fifo", "Partial consumption and in-place compaction", fifo())
    yield workload(37, "Depot reservation", "depot", "Packed records and aggregate volume cap", depot())
    yield workload(38, "Risk window", "risk_window", "Signed scale and bias over a bounded view", risk())
    yield workload(39, "Dual rate limit", "rate_limit", "Quantity and call buckets with carry", buckets())
    yield workload(40, "Timelock", "timelock", "Schedule, cancel and release with a floor", timelock())
