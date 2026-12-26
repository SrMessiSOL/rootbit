from run_upgrade import run, token, t22, out, Path, errors, bundle
from collections import Counter

src = Path(__file__).with_name("exchange_interface.root").read_text()
binary = bundle([(0, src)], errors=errors)
print(len(binary), flush=True)
original = (out / "upgrade-original.so").read_bytes()
(out / "interface.so").write_bytes(binary)
for old, new in [(token, t22), (t22, token), (token, token), (t22, t22)]:
    counts = Counter()
    for case, n in [
        (c, 0)
        for c in "normal delegate allowance extended funds decimals vault frozen owner0 owner1 owner2 owner3 owner4".split()
    ] + [("multi", i) for i in range(1, 12)]:
        for q in (1, 23456, 2**40):
            a, b = [run(x, old, new, case, n, q) for x in (original, binary)]
            assert a[:3] == b[:3], (case, n, q, a[0], b[0], a[1] == b[1], a[2] == b[2])
            assert (a[0] == "ok") == (case in ("normal", "delegate", "extended") or n >= 2)
            counts[a[0] == "ok"] += 1
            if case == "normal" and q == 1:
                print(old == t22, new == t22, a[3], b[3])
    print(counts)

for old in (token, t22):
    for case in ("fee", "disabled_hook", "hook"):
        for q in (1, 100, 101, 99999):
            a, b = [run(x, old, t22, case, 0, q) for x in (original, binary)]
            if q == 1:
                print(case, a[0], b[0])
            assert a[:3] == b[:3] and (a[0] == "ok") == (case != "hook")

for before, after in [
    ("signers 11", "signers 0"),
    ("signers 11", "signers 17"),
    ("signers(members)", "signers(missing)"),
    ("token_any old", "token_any owner"),
    ("authority(owner),signers(members)", "authority(owner)"),
    ("signers(members)", "write(members)"),
    ("account members remaining signers 11", "account members remaining signers 11\naccount other"),
]:
    assert before in src
    try:
        bundle([(0, src.replace(before, after))], errors=errors)
    except ValueError:
        pass
    else:
        raise AssertionError(after)
