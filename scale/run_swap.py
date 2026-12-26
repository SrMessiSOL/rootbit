import csv, random, struct, statistics
from run_numbers import execute, out

M = 2**64 - 1


def oracle(x, y, n, t, o, r, q, m):
    if not x * y * q or (n and n >= t) or (o and o >= r):
        return 6000, None
    fees = sum(max(1, q * a // b) for a, b in [(n, t), (o, r)] if a)
    if fees >= q:
        return 6001, None
    k = x * y
    limit = x + q - fees
    if k < limit:
        return 6002, None
    received = y * (q - fees) // limit
    if not received:
        return 6002, None
    if received < m:
        return 6003, None
    ny = y - received
    nx = 1 + (k - 1) // ny + fees
    if nx > M:
        return 6004, None
    if nx * ny < k or not 0 < nx - x <= q:
        raise ValueError("invariant")
    return 0, (nx, ny, n, t, o, r, nx - x, received)


rng = random.Random(870)
vectors = [
    (x, y, n, t, o, r, q, m)
    for x, y in [(100, 100), (3, 999), (10**12, 10**9), (M, M), (M - 10000, M // 2), (1, 0)]
    for n, t, o, r in [
        (0, 0, 0, 0),
        (0, 1, 0, 1),
        (25, 10000, 5, 10000),
        (1, 2, 1, 2),
        (1, 0, 0, 1),
    ]
    for q in [0, 1, 3, 19, 1000, M]
    for m in [0, 10]
]
for i in range(192):
    x, y, q = [rng.randrange(1, 1 << rng.choice([12, 32, 48, 64])) for _ in range(3)]
    v = (x, y, 25, 10000, 5, 10000, q, 0)
    err, res = oracle(*v)
    vectors.append(v[:-1] + (res[-1] + i % 2 if res else 0,))
with (out / "swap.csv").open("w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow("mode case x y n t o r q minimum error bytes cu".split())
    for mode, suffix in [("rust", "-rust"), ("anchor", "-anchor"), ("rootbit", "")]:
        binary = (out / ("swap" + suffix + ".so")).read_bytes()
        costs = []
        for j, v in enumerate(vectors):
            err, res = oracle(*v)
            old = struct.pack("<8Q", *v[:6], 42, 47).hex()
            status, data, cu = execute(binary, struct.pack("<QQ", *v[6:]).hex(), old)
            if status != ([0, err] if err else None) or data != (
                old if err else struct.pack("<8Q", *res).hex()
            ):
                raise ValueError((mode, j, v, err, status, res, data))
            w.writerow([mode, j, *v, err, len(binary), cu])
            if not err:
                costs.append(cu)
        print(
            mode,
            len(binary),
            len(costs),
            min(costs),
            statistics.median(costs),
            max(costs),
            flush=True,
        )
