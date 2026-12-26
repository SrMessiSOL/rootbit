from pathlib import Path
import sys, statistics, csv, hashlib

out = Path(sys.argv[1])


def read(name):
    with (out / (name + ".csv")).open() as f:
        return list(csv.DictReader(f))


langs = ["rootbit", "rust", "anchor"]
mixed = read("matched")
assert len(mixed) == 60
groups = []
for lang in langs:
    rows = [r for r in mixed if r["lang"] == lang]
    success = [int(r["cu"]) for r in rows if r["status"] == "ok"]
    assert len(rows) == 20 and len(success) == 8
    print(lang, rows[0]["bytes"], statistics.median(success))
    groups.append(rows)
for triple in zip(*groups):
    assert (
        len(
            {
                tuple(
                    r[k] for k in ("reverse", "case", "input", "minimum", "spent", "paid", "calls")
                )
                for r in triple
            }
        )
        == 1
    )
    assert (len({r["status"] for r in triple}) != 1) == (triple[0]["case"] == "frozen")
paths = [read("pool-" + lang) for lang in langs]
assert all(len(p) == 8 for p in paths)
for triple in zip(*paths):
    assert len({tuple(r[k] for k in r if k != "cu") for r in triple}) == 1
for name in ["swap", "ports", "dispatch"]:
    rows = read(name)
    with (Path(__file__).parent / "evidence" / (name + ".csv")).open() as f:
        old = list(csv.DictReader(f))
    assert len(old) == len(rows)
    changes = [
        i
        for i, (a, b) in enumerate(zip(old, rows))
        if any(a[k] != b[k] for k in a if k not in ("cu", "bytes"))
    ]
    assert not changes, (name, changes[:3])
    print(
        name,
        len(rows),
        sum(int(a["cu"]) < int(b["cu"]) for a, b in zip(rows, old)),
        sum(int(a["cu"]) > int(b["cu"]) for a, b in zip(rows, old)),
    )
with (out / "artifacts.csv").open("w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["elf", "bytes", "sha256"])
    for n in ("pool", "live-rust", "live-anchor", "swap", "swap-rust", "swap-anchor", "dlmm_fees"):
        data = (out / (n + ".so")).read_bytes()
        w.writerow([n, len(data), hashlib.sha256(data).hexdigest()])
