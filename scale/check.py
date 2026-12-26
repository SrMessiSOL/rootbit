import csv, sys, statistics
from pathlib import Path

out = Path(sys.argv[1])
for stem, count in [
    ("results", 1614),
    ("integrated", 216),
    ("loops", 68),
    ("next", 24),
    ("compat", 224),
]:
    with (out / (stem + ".csv")).open() as f:
        rows = list(csv.DictReader(f))
    if len(rows) != count or any(r["ok"] != "True" for r in rows):
        raise ValueError(stem)
    print(stem, len(rows))
    if stem not in ("results", "integrated"):
        continue
    for group in sorted(set(r["group"] for r in rows)):
        a = [r for r in rows if r["group"] == group]
        for impl in ("rootbit", "rust", "anchor"):
            b = [r for r in a if r["impl"] == impl and r["negative"] == "False"]
            sizes = {r["name"]: int(r["bytes"]) for r in b}
            print(
                group,
                impl,
                statistics.median(sizes.values()),
                round(statistics.mean(int(r["cu"]) for r in b), 1),
            )
        for i in range(0, len(a), 3):
            if len(
                {tuple(r[k] for k in ("name", "op", "i", "negative")) for r in a[i : i + 3]}
            ) != 1 or [r["impl"] for r in a[i : i + 3]] != ["rootbit", "rust", "anchor"]:
                raise ValueError("unpaired")
        print(
            "error mismatches",
            sum(len(set(r["status"] for r in a[i : i + 3])) > 1 for i in range(0, len(a), 3)),
        )
