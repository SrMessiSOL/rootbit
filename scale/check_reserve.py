from run_numbers import execute, build, raw, Path, out, random, subprocess
import os

oracle = (
    out
    / "lending-target/debug"
    / ("spl-token-lending.exe" if os.name == "nt" else "spl-token-lending")
)
rng = random.Random(395)
wad = 10**18
vectors = [
    (a, b, s, op, q)
    for a, b, s in [
        (0, 0, 0),
        (100, 0, 50),
        (100, wad // 3, 300),
        (1, 0, 2**64 - 1),
        (2**64 - 1, 0, 1),
        (10, 200 * wad, 50),
    ]
    for op in (0, 1)
    for q in (1, 7, 100)
]
vectors += [
    (
        rng.randrange(1, 10**8),
        rng.randrange(10**26),
        rng.randrange(1, 10**8),
        i % 2,
        rng.randrange(10**7),
    )
    for i in range(60)
]
vectors += [(a, 2**128 - 1, s, op, 1) for a in (1, 10**18) for s in (0, 10**18) for op in (0, 1)]
expected = subprocess.run(
    [oracle],
    input="".join(" ".join(map(str, v)) + "\n" for v in vectors),
    text=True,
    capture_output=True,
    check=True,
).stdout.splitlines()
expected = [l for l in expected if l != "Withdraw amount cannot exceed available amount"]
assert len(expected) == len(vectors)


def state(a, b, s, n):
    return raw("u64", a) + raw("u128", b) + raw("u64", s) + raw("u64", n)


runs = []
for name in ("reserve.root", "reserve_scalar.root"):
    binary, _ = build(Path(__file__).with_name(name).read_text())
    cost = []
    for (a, b, s, op, q), ref in zip(vectors, expected):
        old = state(a, b, s, 17)
        status, data, cu = execute(binary, raw("u8", op) + raw("u64", q), old, "state")
        if ref == "err":
            assert status == [0, 11] and data == old, (a, b, s, op, q, status, cu)
        else:
            av, supply, n = map(int, ref.split())
            assert status == None and data == state(av, b, supply, n), (
                a,
                b,
                s,
                op,
                q,
                status,
                data,
                ref,
                cu,
            )
        cost.append(cu)
    runs.append(cost)
    print(len(cost), expected.count("err"), len(binary), min(cost), max(cost))
print(
    "lower/equal/higher CU",
    *[sum((a > b) - (a < b) == i for a, b in zip(*runs)) for i in (-1, 0, 1)],
)
