"""Measure opt-in account scanning, field loads and PDA checks against the same images."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from . import paired
from .catalog import COMMIT


TRIALS = (("compact_scan",), ("packed_loads",), ("compact_scan", "packed_loads"),
          ("inline_bump",), ("compact_scan", "packed_loads", "inline_bump"))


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

    slower_probes = []
    for old, new in zip(before[1:], after[1:], strict=True):
        if [without(c, "rootbit_cu") for c in old] != [without(c, "rootbit_cu") for c in new]:
            raise ValueError("profile changed an excluded outcome")
        for a, b in zip(old, new, strict=True):
            if b.get("rootbit_cu", 0) > a.get("rootbit_cu", 0):
                slower_probes.append(dict(path=a["path"], name=a["name"],
                                          delta=b["rootbit_cu"] - a["rootbit_cu"]))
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
    return dict(slower_probes=slower_probes, smaller=sum(d < 0 for d in sizes), larger=sum(d > 0 for d in sizes),
                bytes_delta=sum(sizes), lower=sum(d < 0 for d in delta),
                equal=delta.count(0), higher=sum(d > 0 for d in delta),
                success_delta=sum(d for d, c in zip(delta, cases) if not c["rejected"]),
                reject_delta=sum(d for d, c in zip(delta, cases) if c["rejected"]), rows=rows)


def review(result, reproduced):
    """A measured precondition for review. Never changes compiler defaults."""
    topics = set()
    for row in result["rows"]:
        if (row["after_bytes"] < row["before_bytes"]
                or any(c["after"] < c["before"] for c in row["costs"])):
            parts = row["path"].split("/")
            framework = next(i for i, part in enumerate(parts) if part in ("native", "pinocchio", "anchor"))
            topics.add("/".join(parts[:framework]))
    reasons = []
    if not reproduced:
        reasons.append("missing independent replay")
    if result["larger"]:
        reasons.append("larger ELF")
    if result["higher"]:
        reasons.append("higher matched CU")
    if result["slower_probes"]:
        reasons.append("higher excluded CU")
    if len(topics) < 2:
        reasons.append("fewer than two improved topics")
    return dict(improved_topics=sorted(topics), blockers=reasons, ready_for_review=not reasons)


def verify_baseline(observed, recorded):
    """Bind the trial to the previous process, including CU and both ELF hashes."""
    rows, gaps, policies = observed
    expected = dict(commit=COMMIT, rows=rows, totals=paired.totals(rows),
                    differences=gaps, policy_cases=policies)
    for key, value in expected.items():
        if key not in recorded or json.loads(json.dumps(value)) != recorded[key]:
            raise ValueError(("unreproduced paired baseline", key))


def trial_digest(flags, observed):
    """Include both ELFs, linked stores, matched cases and excluded probes."""
    payload = dict(commit=COMMIT, flags=flags, observed=observed)
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def reproduce_candidates(elf_dir, inventory):
    # Start with fresh imports and caches. Use reverse trial order to
    # expose any state accidentally shared across profile selections.
    data = subprocess.check_output(
        [sys.executable, "-B", "-m", "scale.foundation.profiles", "--trial-digests",
         "--elf-dir", str(elf_dir.resolve()), "--inventory", str(inventory.resolve())],
        cwd=Path(__file__).resolve().parents[2], text=True)
    digests = json.loads(data)
    if not isinstance(digests, dict) or set(digests) != {" + ".join(flags) for flags in TRIALS}:
        raise ValueError("incomplete candidate replay")
    return digests


def run(elf_dir, inventory, out, reference=None):
    baseline = observe(elf_dir, inventory)
    reference_hash = None
    digests = None
    if reference is not None:
        prior = reference.read_bytes()
        verify_baseline(baseline, json.loads(prior))
        reference_hash = sha256(prior).hexdigest()
        print("Reproduced paired baseline", reference_hash)
        digests = reproduce_candidates(elf_dir, inventory)
    results = {}
    lines = ["### Bundle options relative to the paired Rootbit build", "",
             ("Reproduced the preceding paired report and all candidate profiles, excluding separate sweeps."
              if reference_hash else "Standalone run without an earlier paired report."), "",
             "Negative deltas indicate savings. ELF totals count paths, including shared images. "
             "Selector-free controls stay fixed. Excluded probes must retain their outcomes.", "",
             "The last column compares each trial directly with the pinned upstream images in this run.", "",
             "| Trial | Smaller / larger | Bytes | Lower / equal / higher CU | Success CU | Reject CU | vs upstream L / E / H |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for flags in TRIALS:
        name = " + ".join(flags)
        trial = observe(elf_dir, inventory, flags)
        result = compare(baseline, trial)
        digest = trial_digest(flags, trial)
        if digests is not None and digests[name] != digest:
            raise ValueError(("unreproduced candidate", name))
        result["reproduced_sha256"] = digest if digests is not None else None
        result["review"] = review(result, digests is not None)
        stats = paired.totals(trial[0])
        result["vs_upstream"] = {k: stats[k] for k in ("less_cu", "equal_cu", "more_cu")}
        results[name] = result
        print(name, without(result, "rows", "slower_probes", "review"))
        lines.append(f"| {name} | {result['smaller']} / {result['larger']} | {result['bytes_delta']} | "
                     f"{result['lower']} / {result['equal']} / {result['higher']} | "
                     f"{result['success_delta']} | {result['reject_delta']} | "
                     f"{stats['less_cu']} / {stats['equal_cu']} / {stats['more_cu']} |")
    lines.extend(["", "#### Experimental options", "",
                  "Review requires independent replay, improvements on two distinct topics and "
                  "no larger image or higher CU in a pair or excluded probe. This does not change defaults.", ""])
    for name, trial in results.items():
        assessment = trial["review"]
        conclusion = ", ".join(assessment["blockers"]) or "ready for broader review"
        count = len(assessment["improved_topics"])
        lines.append(f"- `{name}` ({count} improved {'topic' if count == 1 else 'topics'}) — {conclusion}.")
        print(name, conclusion)
    report = dict(commit=COMMIT, inventory_sha256=sha256(inventory.read_bytes()).hexdigest(),
                  paired_report_sha256=reference_hash, baseline=paired.OPTIONS, trials=results)
    out.mkdir(parents=True, exist_ok=True)
    (out / "foundation-profiles.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    (out / "foundation-profiles.md").write_text("\n".join(lines) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="require reproduction of an earlier foundation-pairs.json")
    for arg in ("elf-dir", "inventory"):
        parser.add_argument("--" + arg, type=Path, required=True)
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("--out", type=Path)
    output.add_argument("--trial-digests", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.trial_digests:
        print(json.dumps({" + ".join(flags): trial_digest(flags, observe(args.elf_dir, args.inventory, flags))
                          for flags in reversed(TRIALS)}))
    else:
        run(args.elf_dir, args.inventory, args.out, args.baseline)
