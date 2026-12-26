"""Summarize each operation separately so that rejection mix remains visible."""

from pathlib import Path
import csv, sys, statistics, hashlib

out = Path(sys.argv[1])
for source in ("ports", "originals"):
    rows = list(csv.DictReader((out / (source + ".csv")).open()))
    groups = {}
    for row in rows:
        group = (
            row["name"],
            row.get("lang", row.get("implementation")),
            row["case"] if source == "originals" else ("ok" if row["status"] == "0" else "error"),
            int(row["bytes"]),
        )
        groups.setdefault(group, []).append(int(row["cu"]))
    for key, cu in groups.items():
        print(*key, len(cu), min(cu), statistics.median(cu), max(cu))
with (out / "elf-manifest.csv").open("w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["file", "bytes", "sha256"])
    for p in sorted(out.glob("*.so")):
        data = p.read_bytes()
        w.writerow([p.name, len(data), hashlib.sha256(data).hexdigest()])
