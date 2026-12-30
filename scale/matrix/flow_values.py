"""Compare shift folding alone and full value flow against the #125 profile.

Each variant must preserve every signed outcome and avoid increases in ELF
size or individual CU. Compare the full pass to shift folding as well.
Supply --reference frame-values.json to tie controls to an earlier replay.
"""
import argparse
import json
from pathlib import Path

from scale.matrix import frame_values as frame
from scale.matrix.run import digest, require


# GitHub Actions run 52858903450. Keep all three populations separate.
PIN = "848fb2d7c97dba7594dff7a445a2cd56007ed5dc"
CONTROL = {
    # Programs, transactions, accepted, combined ELF bytes, combined CU.
    "matrix": (49, 278, 151, 142872, 83393),
    "dispatch": (2, 148, 104, 18648, 174103),
    "loops": (2, 15, 7, 1320, 10919),
}


def trial(option):
    def pair(base):
        return base, dict(base, **{option: True})
    report = frame.compare(pair(frame.PROFILES[1]), pair(frame.ROUTES[1]))
    print(option, json.dumps(report["summary"], sort_keys=True), flush=True)
    return report


def check_control(report):
    frame.check(report)
    for group, expected in CONTROL.items():
        metrics = report["summary"][group]
        actual = tuple(metrics[k] for k in ("programs", "cases", "accepted", "base_bytes", "base_cu"))
        require(actual == expected, f"{group}: control differs from #125: {actual}")


def match(before, after, *, reference=False):
    """Match each baseline, including signed messages, before attributing deltas."""
    mode = "test" if reference else "base"
    for old, new in zip(frame.all_rows(before), frame.all_rows(after), strict=True):
        name = new["name"]
        # The fixture digest commits to source, each input and the complete
        # recorded receipt except costs. The original #125 artifact predates
        # the dispatch IR trace. Same-revision replays always include it.
        require(old["fixture"] == new["fixture"] and old["source_sha256"] == new["source_sha256"],
                f"{name}: changed source or receipts")
        if not (reference and before["revision"] == PIN and old["source"] == "dispatch"):
            require(old["verification"]["ir_sha256"] == new["verification"]["ir_sha256"],
                    f"{name}: changed IR")
        require(old[f"{mode}_sha256"] == new["base_sha256"], f"{name}: different control ELF")
        if not reference:
            require(new["test_bytes"] <= old["test_bytes"], f"{name}: larger than shifts alone")
        for a, b in zip(old["cases"], new["cases"], strict=True):
            require(a["tx_sha256"] == b["tx_sha256"] and a[f"{mode}_cu"] == b["base_cu"],
                    f"{name} {b['label']}: different control transaction or CU")
            if not reference:
                require(b["test_cu"] <= a["test_cu"], f"{name} {b['label']}: costlier than shifts alone")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reference", type=Path, help="frame-values.json from #125 or the current checkout")
    args = parser.parse_args()
    shifts = trial("shift_pairs")
    full = trial("flow_values")
    full.update(baseline_revision=PIN, shift_pairs=shifts)
    if args.reference:
        raw = args.reference.read_bytes()
        ref = json.loads(raw)
        full["reference"] = dict(revision=ref["revision"], sha256=digest(raw))
    # Preserve the per-case evidence even when one cost grows.
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(full, indent=2) + "\n", encoding="utf-8")
    for report in (shifts, full):
        check_control(report)
    require(shifts["revision"] == full["revision"], "revision changed between builds")
    match(shifts, full)
    if args.reference:
        require(ref["revision"] in (PIN, full["revision"]) and ref["experiment"] == full["control"]
                and ref["dispatch_options"][1] == full["dispatch_options"][0], "wrong frame reference")
        match(ref, full, reference=True)


if __name__ == "__main__":
    main()
