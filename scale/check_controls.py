from run_upgrade import errors, handler, bundle, run, token, t22, out
from statistics import median

original = (out / "upgrade-original.so").read_bytes()
for lang in ("rust", "pin", "anchor", "rootbit"):
    binary = (
        bundle([(0, handler(token, t22, 0))], errors=errors)
        if lang == "rootbit"
        else (out / f"exchange-{lang}.so").read_bytes()
    )
    costs = []
    for case in "normal delegate allowance extended funds decimals vault frozen".split():
        for q in (1, 23456, 2**40):
            a, b = [run(x, token, t22, case, 0, q) for x in (original, binary)]
            assert a[:3] == b[:3], (lang, case, a[0], b[0], a[1] == b[1], a[2] == b[2])
            if case == "normal":
                costs.append(b[3])
    print(lang, len(binary), median(costs))
