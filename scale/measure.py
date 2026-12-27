import csv, sys, statistics, struct
from pathlib import Path

src = Path(sys.argv[1])
out = Path(sys.argv[2])
sys.path.insert(0, str(src / "experiments/rootbit_compare"))
from compare import replay, digest

pid = "3qbR1eZRqXUWroWKKYhbDmR3FfqTHfqSU8zZSxtANzYh"


def data(*words):
    return struct.pack("<" + "Q" * len(words), *words).hex()


def vectors():
    for group in ("suite", "defi"):
        for name, op, *raw in csv.reader((src / group / "vectors.csv").open()):
            nums = list(map(int, raw))
            if group == "suite":
                code, i, x, y, z, v, w = nums
                initial = [v]
                final = [w]
            else:
                i, code, x, y, z = nums[:5]
                initial = nums[5:9]
                final = nums[9:13]
            for negative in (False, True):
                ix = dict(
                    accounts=[["cell", "sw" if group == "defi" else "w"]],
                    data="01" + data(code, 0 if negative else x, y, z),
                )
                case = dict(
                    program=pid,
                    keys=dict(user="@payer", cell="@state"),
                    initial=dict(
                        user=dict(lamports=10**9),
                        cell=dict(owner="$program", lamports=10**8, data=data(42, *initial)),
                    ),
                    steps=[dict(label=op, payer="user", ix=[ix])],
                )
                yield (
                    group,
                    name,
                    op,
                    i,
                    negative,
                    case,
                    data(42, *(initial if negative else final)),
                )


def measure():
    with (out / "results.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow("group name op i negative impl bytes cu status ok hash".split())
        for group, name, op, i, negative, case, expected in vectors():
            message = None
            for impl in ("rootbit", "rust", "anchor"):
                elf = (out / f"{name}-{impl}.so").read_bytes()
                r = replay(case, elf)[0]
                if message and message != r["message"]:
                    raise ValueError("message mismatch")
                message = r["message"]
                a = r["accounts"]["cell"]
                ok = (
                    (r["status"] is not None) == negative
                    and a["data"] == expected
                    and a["lamports"] == 10**8
                    and a["owner"] == pid
                    and r["accounts"]["user"]["lamports"] == 10**9 - r["fee"]
                )
                w.writerow(
                    [
                        group,
                        name,
                        op,
                        i,
                        negative,
                        impl,
                        len(elf),
                        r["cu"],
                        r["status"],
                        ok,
                        digest(elf),
                    ]
                )


if __name__ == "__main__":
    measure()
