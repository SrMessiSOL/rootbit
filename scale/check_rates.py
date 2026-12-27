from run_numbers import execute, build, raw, Path, out, random, subprocess
import os

oracle = (
    out
    / "lending-target/debug"
    / ("spl-token-lending.exe" if os.name == "nt" else "spl-token-lending")
)
elf, _ = build(Path(__file__).with_name("rates.root").read_text())
wad = 10**18
rng = random.Random(138)
vectors = [
    (a, b, t, *curve)
    for a, b in [
        (0, 0),
        (1, 0),
        (0, wad),
        (1, 4 * wad - 1),
        (1, 4 * wad),
        (1, 4 * wad + 1),
        (2**64 - 1, 2**128 - 1),
    ]
    for t in (0, 80, 100)
    for curve in [(1, 10, 90), (10, 5, 3)]
]
vectors.extend(
    (
        rng.getrandbits(64),
        rng.getrandbits(128),
        rng.randrange(101),
        *sorted(rng.sample(range(101), 3)),
    )
    for _ in range(100)
)
expected = subprocess.run(
    [oracle],
    input="".join(f"{a} {b} 0 2 {t} {mi} {op} {ma}\n" for a, b, t, mi, op, ma in vectors),
    capture_output=True,
    text=True,
    check=True,
).stdout.splitlines()
cost = []
for v, ref in zip(vectors, expected, strict=True):
    old = "ab" * 32
    args = raw("u64", v[0]) + raw("u128", v[1]) + "".join(raw("u8", i) for i in v[2:])
    status, data, cu = execute(elf, args, old)
    want = (
        ([0, 11], old)
        if ref == "err"
        else (None, "".join(raw("u128", int(n)) for n in ref.split()))
    )
    assert (status, data) == want, (v, status, data, ref)
    cost.append(cu)
print(len(cost), expected.count("err"), len(elf), min(cost), max(cost))
