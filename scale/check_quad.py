from run_numbers import execute, raw, build, bounds, source_for, random
from itertools import product

rng = random.Random(480)
for t, op in product(["i256", "u256"], ["add", "sub"]):
    src, _ = source_for(t, op)
    elf, _ = build(src)
    low, high = bounds(t)
    edges = [
        x
        for x in [low, low + 1, -(2**128), -1, 0, 1, 2**64 - 1, 2**128, high - 1, high]
        if low <= x <= high
    ]
    pairs = list(product(edges, repeat=2)) + [
        (rng.randint(low, high), rng.randint(low, high)) for _ in range(128)
    ]
    for x, y in pairs:
        r = x + y if op == "add" else x - y
        old = "ab" * 32
        want = (None, raw(t, r)) if low <= r <= high else ([0, 11], old)
        got = execute(elf, raw(t, x) + raw(t, y), old)[:2]
        assert got == want, (x, y, got, want)
    print(t, op, len(pairs), len(elf))

# Two account fields, second write can fail after first succeeds.
for t in ("u256", "i256"):
    src = f"""program ledger
checked integers
input amount:{t}
account result signer mut owned left:{t} right:{t}
result.left = result.left - amount
result.right = result.right + amount
accept
"""
    elf, _ = build(src)
    _, high = bounds(t)
    for right in (0, high):
        initial = raw(t, 8) + raw(t, right)
        got = execute(elf, raw(t, 3), initial)[:2]
        assert got == (([0, 11], initial) if right else (None, raw(t, 5) + raw(t, 3)))
