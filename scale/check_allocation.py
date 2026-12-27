from run_numbers import build, execute, raw, Path, random

elf, _ = build(Path(__file__).with_name("allocation.root").read_text())
m = 2**128 - 1
rng = random.Random(327)
cases = [(m, m, m), (m, m, m - 1), (m, 1, 0), (1, 1, 2), (0, 0, 1), (m, 1, 1)]
cases.extend(tuple(rng.getrandbits(128) for _ in range(3)) for _ in range(128))
for x, y, d in cases:
    old = "ab" * 16
    result = execute(elf, "".join(raw("u128", n) for n in (x, y, d)), old)
    expected = (None, raw("u128", x * y // d)) if d and x * y // d <= m else ([0, 11], old)
    assert result[:2] == expected, (x, y, d, result, expected)
print(len(cases), len(elf))

source = Path(__file__).with_name("allocation.root").read_text()
elf, _ = build(
    source.replace("shares:u128", "shares:u128 extra:u128").replace(
        "price,shares)", "price,shares,extra)"
    )
)
for x, y, d in cases:
    extra = m if x == m else rng.getrandbits(128) if d else 0
    result = execute(elf, "".join(raw("u128", n) for n in (x, y, d, extra)), old)
    total = d + extra
    expected = (
        (None, raw("u128", x * y // total)) if total and x * y // total <= m else ([0, 11], old)
    )
    assert result[:2] == expected, (x, y, d, extra, result, expected)
print(len(cases), len(elf))
