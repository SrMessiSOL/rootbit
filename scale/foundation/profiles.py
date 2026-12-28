"""Measure opt-in dispatch and load changes on the same rebuilt upstream images."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from . import paired
from .catalog import COMMIT


TRIALS = (("compact_scan",), ("packed_loads",), ("compact_scan", "packed_loads"))


def observe(elf_dir, inventory, flags=()):
    # One sequential CLI process. The bundle fixtures import the same options
    # object. The raw (selector-free) fixtures stay fixed as controls.
    saved = paired.OPTIONS.copy()
    try:
        paired.OPTIONS.update(dict.fromkeys(flags, True))
        rows = paired.full_suite(elf_dir, inventory=inventory)
        return rows, paired.differences(elf_dir), paired.policy_cases(elf_dir)
    finally:
        paired.OPTIONS.clear()
        paired.OPTIONS.update(saved)


def without(row, *keys):
    return {k: v for k, v in row.items() if k not in keys}


def compare(before, after):
    def identity(row):
        # Each build checks store PCs against its own ELF in full_suite.
        return (without(row, "cases", "rootbit_bytes", "rootbit_sha256", "fields"),
                [without(f, "pcs") for f in row.get("fields", [])])

    for old, new in zip(before[1:], after[1:], strict=True):
        if [without(c, "rootbit_cu") for c in old] != [without(c, "rootbit_cu") for c in new]:
            raise ValueError("profile changed an excluded outcome")
    rows = []
    for old, new in zip(before[0], after[0], strict=True):
        if old["status"] != "paired" or identity(old) != identity(new):
            raise ValueError(("profile changed the reference or write inventory", old["path"]))
        costs = []
        for a, b in zip(old["cases"], new["cases"], strict=True):
            if without(a, "rootbit_cu") != without(b, "rootbit_cu"):
                raise ValueError(("profile changed a receipt", old["path"], a["name"]))
            costs.append(dict(name=a["name"], tx_sha256=a["tx_sha256"],
                              rejected=a["error"] is not None, before=a["rootbit_cu"], after=b["rootbit_cu"]))
        rows.append(dict(path=old["path"], before_sha256=old["rootbit_sha256"],
                         after_sha256=new["rootbit_sha256"], before_bytes=old["rootbit_bytes"],
                         after_bytes=new["rootbit_bytes"], costs=costs))
    cases = [c for r in rows for c in r["costs"]]
    if not cases:
        raise ValueError("no paired evidence")
    sizes = [r["after_bytes"] - r["before_bytes"] for r in rows]
    delta = [c["after"] - c["before"] for c in cases]
    return dict(smaller=sum(d < 0 for d in sizes), larger=sum(d > 0 for d in sizes),
                bytes_delta=sum(sizes), lower=sum(d < 0 for d in delta),
                equal=delta.count(0), higher=sum(d > 0 for d in delta),
                success_delta=sum(d for d, c in zip(delta, cases) if not c["rejected"]),
                reject_delta=sum(d for d, c in zip(delta, cases) if c["rejected"]), rows=rows)


def run(elf_dir, inventory, out):
    baseline = observe(elf_dir, inventory)
    results = {}
    lines = ["### Bundle options relative to the paired Rootbit build", "",
             "Negative deltas indicate savings. ELF totals count paths, including shared images. "
             "Selector-free controls stay fixed. Excluded probes must retain their outcomes.", "",
             "| Trial | Smaller / larger | Bytes | Lower / equal / higher CU | Success CU | Reject CU |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for flags in TRIALS:
        name = " + ".join(flags)
        result = compare(baseline, observe(elf_dir, inventory, flags))
        results[name] = result
        print(name, without(result, "rows"))
        lines.append(f"| {name} | {result['smaller']} / {result['larger']} | {result['bytes_delta']} | "
                     f"{result['lower']} / {result['equal']} / {result['higher']} | "
                     f"{result['success_delta']} | {result['reject_delta']} |")
    report = dict(commit=COMMIT, inventory_sha256=sha256(inventory.read_bytes()).hexdigest(),
                  baseline=paired.OPTIONS, trials=results)
    out.mkdir(parents=True, exist_ok=True)
    (out / "foundation-profiles.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    (out / "foundation-profiles.md").write_text("\n".join(lines) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("elf-dir", "inventory", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    run(args.elf_dir, args.inventory, args.out)
