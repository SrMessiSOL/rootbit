from run_numbers import execute, raw, build, bounds, source_for, random

casts = 0
from itertools import product

rng = random.Random(256)
for t, op in product(("u256", "i256"), ("mul", "div", "rem")):
    low, high = bounds(t)
    src, _ = source_for(t, op)
    elf, _ = build(src)
    edges = [x for x in (low, low + 1, -1, 0, 1, 2, 2**64, 2**128 - 1, high) if low <= x <= high]
    pairs = (
        list(product(edges, repeat=2))
        + [(rng.randint(low, high), rng.randint(low, high)) for _ in range(40)]
        + [(rng.getrandbits(126), rng.getrandbits(126)) for _ in range(30)]
    )
    costs = []
    for x, y in pairs:
        if op == "mul":
            r = x * y
        elif y == 0 or (x == low < 0 and y == -1):
            r = high + 1
        else:
            q = abs(x) // abs(y) * (-1 if (x < 0) != (y < 0) else 1)
            r = q if op == "div" else x - q * y
        old = "ab" * 32
        want = (None, raw(t, r)) if low <= r <= high else ([0, 11], old)
        status, data, cu = execute(elf, raw(t, x) + raw(t, y), old)
        assert (status, data) == want, (op, x, y, status, data, want)
        if x == 2 and y == 1:
            print("small", op, cu)
        costs.append(cu)
    print(t, op, len(pairs), len(elf), max(costs), flush=True)
for t, u in product(
    ("i256", "u256"), [s + str(n) for s in "ui" for n in (8, 16, 32, 64, 128, 256)]
):
    for a, b in [(t, u), (u, t)]:
        src = f"""program cast
checked integers
input amount:{a}
account result signer mut owned value:{b}
result.value = {b}(amount)
accept
"""
        elf, _ = build(src)
        l, h = bounds(a)
        lo, hi = bounds(b)
        for x in set([l, h, 0, -1, 1, lo, hi, lo - 1, hi + 1]):
            if l <= x <= h:
                old = "ab" * (int(b[1:]) // 8)
                want = (None, raw(b, x)) if lo <= x <= hi else ([0, 11], old)
                casts += 1
                got = execute(elf, raw(a, x), old)[:2]
                assert got == want, (a, b, x, want, got)
print("casts ok", casts)

# Independent two-output ledger. The second write must roll back the
# first one on a zero denominator.
for t in ("i256", "u256"):
    src = f"""program allocation
checked integers
input units:{t} price:{t} shares:{t}
account result signer mut owned total:{t} per_share:{t}
result.total = units * price
result.per_share = result.total / shares
accept
"""
    elf, _ = build(src)
    for x, y, d in [(2**90, 2**80, 2**40), (9, 13, 0), (23, 11, 7)]:
        old = "ab" * 64
        got = execute(elf, raw(t, x) + raw(t, y) + raw(t, d), old)
        assert got[:2] == ((None, raw(t, x * y) + raw(t, x * y // d)) if d else ([0, 11], old)), got
        print("ledger", t, got[2])
