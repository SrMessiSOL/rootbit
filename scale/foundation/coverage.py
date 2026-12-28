"""Account for every upstream path, keeping different kinds of comparisons separate."""
import argparse
from collections import Counter
import json
from pathlib import Path

from .catalog import COMMIT, COUNTS
from .run import GROUPS


def classify(report, row):
    if not row["cases"]:
        raise ValueError("empty comparison")
    if report == "pairs" and row["status"] != "paired":
        raise ValueError("model-only path")
    if report in ("pairs", "extra", "transition"):
        return "signed ABI"
    if report == "logs":
        return {"exact": "exact logs", "normalized ID": "normalized ID"}[row["comparison"]]
    if report in ("token22", "cancel", "refund"):
        kinds = {c["comparison"] for c in row["cases"]}
        if kinds == {"strict"} and report == "token22":
            return "signed ABI"
        if "adapted success" in kinds and kinds <= {"adapted success", "adapted rejection"}:
            return "adapted workflow"
    raise ValueError(("no comparable behavior", row["path"]))


def inventory(group, probes, reports):
    expected = {k: COUNTS[k] for k in GROUPS[group]}
    paths = {r["path"]: r for r in probes["rows"]}
    if (probes["commit"] != COMMIT or len(paths) != len(probes["rows"])
            or Counter(r["framework"] for r in paths.values()) != expected):
        raise ValueError("incomplete pinned inventory")
    measured = {}
    for name, doc in reports.items():
        if doc["commit"] != COMMIT or doc.get("group", group) != group:
            raise ValueError(("wrong comparison group", name))
        for row in doc["rows"]:
            path = row["path"]
            peer = paths.get(path)
            if path in measured or peer is None:
                raise ValueError(("duplicate or unknown path", path))
            if (not peer.get("elf_sha256") or row["upstream_sha256"] != peer["elf_sha256"]
                    or row["upstream_bytes"] != peer["elf_bytes"]):
                raise ValueError(("image mismatch", path))
            if path == "basics/cross-program-invocation/anchor/programs/hand":
                lever = paths.get(path.removesuffix("hand") + "lever")
                keys = ("path", "program_id", "elf_bytes", "elf_sha256")
                if not lever or row.get("dependency") != {k: lever[k] for k in keys}:
                    raise ValueError(("Lever dependency mismatch", path))
            measured[path] = classify(name, row)
    return {p: measured.get(p, "reference only") for p in sorted(paths)}


def save(group, out):
    def read(stem):
        return json.loads((out / (stem + ".json")).read_text(encoding="utf8"))
    names = [] if group == "asm" else ["extra", "logs", "token22", "transition", "cancel", "refund"]
    if group == "core":
        names.append("pairs")
    rows = inventory(group, read("foundation"), {key: read("foundation-" + key) for key in names})
    counts = Counter(rows.values())
    lines = [f"### Comparison coverage ({group})", "",
             "Each upstream executable appears once. The category describes selected cases, "
             "not complete instruction coverage. See the individual reports for known differences.", "",
             "| Evidence | Paths |", "| --- | ---: |"]
    lines.extend(f"| {name} | {n} |" for name, n in sorted(counts.items()))
    lines.extend(["", "#### Upstream paths still without a paired case", ""])
    lines.extend(f"- `{p}`" for p, value in rows.items() if value == "reference only")
    report = dict(commit=COMMIT, group=group, counts=counts, paths=rows)
    (out / "foundation-coverage.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    (out / "foundation-coverage.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print(group, len(rows), dict(counts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", required=True, choices=GROUPS)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    save(args.group, args.out)
