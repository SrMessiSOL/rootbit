"""Compare independent scalar oracles and actual signed local executions."""

import csv, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from measure import replay, data, pid, out
from test_native_loops import build, inventory, analyze, HEADER
from rb.profile import enforce_budget


def recurrence(n):
    return (
        HEADER.replace("cutoff:u64 stop:u64", "tag:u8 op:u64 x:u64 y:u64 z:u64").replace(
            "inventory", "recurrence"
        )
        + f"""require tag == 1
require op == 0
require z > 0
for i in 0..{n}
    cell.value = (cell.value * x + y) / z
done
accept
"""
    )


def probes(n):
    for x, y, z, v in [
        (101, 13, 100, 10000),
        (5, 7, 6, 542),
        (3, 1, 0, 0),
        (2, 1, 2, 2**63),
        (2, 2, 2, 2**63 - 1),
    ]:
        w = v
        status = None
        for _ in range(n):
            if not z:
                status = [0, 13]
                break
            if w * x + y >= 2**64:
                status = [0, 11]
                break
            w = (w * x + y) // z
        yield "recurrence", recurrence(n), "01" + data(0, x, y, z), v, status, v if status else w
    for cutoff, stop in [(0, n), (n, n), (n // 2, n), (n // 2, n - 1), (1, 0)]:
        status = None if stop == n else [0, 99]
        yield (
            "inventory",
            inventory(n),
            data(cutoff, stop),
            7,
            status,
            7 if status else 7 + n + min(cutoff, n),
        )
    nested = (
        HEADER
        + f"""for i in 0..{n}
    for j in 0..3
        cell.value = cell.value + i + j
    done
done
accept
"""
    )
    yield "nested", nested, data(0, 0), 1, None, 1 + 3 * n * (n + 1) // 2


def run():
    for n in [1, 4, 16, 32, 64, 65, 257]:
        for index, (name, source, args, v, status, w) in enumerate(probes(n)):
            for native in [True, False] if n <= 64 else [False]:
                c, elf = build(source, native)
                budget = analyze(c)["max_instructions"]
                try:
                    enforce_budget(c, budget - 1)
                except ValueError:
                    pass
                else:
                    raise ValueError("budget not enforced")
                ix = dict(accounts=[["cell", "w"]], data=args)
                case = dict(
                    program=pid,
                    keys=dict(user="@payer", cell="@state"),
                    initial=dict(
                        user=dict(lamports=10**9),
                        cell=dict(owner="$program", lamports=10**8, data=data(42, v)),
                    ),
                    steps=[dict(label=name, payer="user", ix=[ix])],
                )
                r = replay(case, elf)[0]
                if (
                    r["status"] != status
                    or r["accounts"]["cell"]["data"] != data(42, w)
                    or r["cu"] > budget
                ):
                    raise ValueError(
                        (
                            name,
                            n,
                            index,
                            native,
                            r["status"],
                            status,
                            r["accounts"]["cell"]["data"],
                            data(42, w),
                            r["cu"],
                            budget,
                        )
                    )
                yield [
                    name,
                    n,
                    index,
                    "native" if c.repeat_bounds else "expanded",
                    len(elf),
                    r["cu"],
                    budget,
                    status,
                ]


rows = list(run())
out.mkdir(exist_ok=True)
with (out / "native.csv").open("w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow("program iterations case mode bytes cu upper status".split())
    writer.writerows(rows)
print(len(rows), "matched")
