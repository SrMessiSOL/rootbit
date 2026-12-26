"""Independent one-step probes, always fork the same prestate."""

from original_cases import *
from statistics import median
from random import Random

varied = "--varied" in sys.argv
holdout = "--holdout" in sys.argv or varied
rng = Random(528073 if holdout else 90210)
codes = [(out / n).read_bytes() for n in ("upstream.so", "abi.so")]


def snapshot(vm):
    return [
        (k, vm.get_account(k))
        for k in (pool, source, dest, left, right, shares, lp, fee_key, host, ma, mb)
    ]


def probe(label, ix, keys):
    rows = []
    for vm in vms:
        for k, acc in snap:
            vm.set_account(k, acc)
        rows.append(step(vm, ix, keys))
    a, b, c, d = rows[0]
    x, y, z, t = rows[1]
    diff = [i for i, (r, s) in enumerate(zip(c, z)) if r != s]
    w.writerow([curve, param, fees[2], label, ix.hex(), a, x, diff, d == t, b, y])
    if diff or a != x or d != t:
        issues.append((curve, param, fees[2], label, a, x, diff, d == t))


issues = []
with (out / ("varied.csv" if varied else "holdout.csv" if holdout else "extended.csv")).open(
    "w", newline=""
) as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow("curve param owner case data original rootbit changes same_cpi cu_spl cu_rb".split())
    for curve, param in [(0, 0), (1, 13), (2, 87001)] if holdout else [(0, 0), (1, 7), (2, 23456)]:
        for fees in (
            [(1, 10000, 0, 0, 0, 0, 0, 0), (17, 10000, 7, 10000, 5, 10000, 1, 3)]
            if holdout
            else [(0, 0, 0, 0, 0, 0, 0, 0), (3, 1000, 2, 1000, 3, 1000, 1, 4)]
        ):
            vms = list(map(fixture, codes))
            if varied:
                for vm in vms:
                    for k, q in [(left, 900000001), (right, 700000003)]:
                        acc = vm.get_account(k)
                        vm.set_account(
                            k, Account(acc.lamports, acc.data[:64] + u(q) + acc.data[72:], token)
                        )
                    for k,q in [(ma,902000001),(mb,704000003)]:
                        acc=vm.get_account(k)
                        vm.set_account(k,Account(acc.lamports,acc.data[:36]+u(q)+acc.data[44:],token))
            cases = {k: (d, keys) for k, d, keys in scenarios(curve, param, fees)}
            init, keys = cases["init"]
            snap = snapshot(vms[0])
            probe("init", init, keys)
            for k, a in snap:
                vms[0].set_account(k, a)
            assert step(vms[0], init, keys)[0] == "ok"
            snap = snapshot(vms[0])
            for label in ["swap", "reverse", "deposit", "withdraw", "single-in", "single-out"]:
                raw, keys = cases[label]
                for q in (
                    [rng.randrange(1, 250000) for _ in range(16)]
                    if holdout
                    else [1, 2, 17, 1001, 39999, 100000, 10**7]
                    + [rng.randrange(3, 50000) for _ in range(4)]
                ):
                    bounds = (
                        [2**63] * 2
                        if label == "deposit"
                        else [0] * 2
                        if label == "withdraw"
                        else [2**63]
                        if label == "single-out"
                        else [0]
                    )
                    ix = raw[:1] + u(q) + b"".join(map(u, bounds))
                    probe(label, ix, keys)
                    if label in ("single-in", "single-out"):
                        probe(
                            label + "-other",
                            ix,
                            [
                                {source: dest, ma: mb}.get(k, k)
                                if label == "single-in"
                                else {dest: source, mb: ma}.get(k, k)
                                for k in keys
                            ],
                        )
                    if fees[2] and label == "swap":
                        probe("no-host", ix, keys[:-1])
print(len(issues))
for i in issues[:4]:
    print(i)

if issues:
    raise SystemExit(1)
