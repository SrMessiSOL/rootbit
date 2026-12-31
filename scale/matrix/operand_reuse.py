"""Compare operand reuse against a fresh replay of #127 in GitHub Actions.

The original control ELF, IR, signed transaction, receipt and per-case CU
must match before attributing any difference to the new option. Preserve all
53 workloads and their negative controls, including cases without a saving.
"""
import argparse
import json
from pathlib import Path

from rb import build_profile
from scale.matrix import flow_values as flow, frame_values as frame
from scale.matrix.run import digest, require


PIN = "f80d2ec987a3987a97457caf3fc386f2a49b254e"
# Programs, signed transactions, accepted, combined ELF bytes and CU from run 52862575077.
CONTROL = {
    "matrix": (49, 278, 151, 141368, 83148),
    "dispatch": (2, 148, 104, 18568, 173897),
    "loops": (2, 15, 7, 1320, 10919),
}


def pair(options):
    control = dict(options, flow_values=True)
    return control, dict(control, operand_reuse=True)


def compare_reference(ref, report):
    require(ref["revision"] == PIN, "expected the original #127 checkout")
    require(ref["experiment"] == report["control"] and
            ref["dispatch_options"][1] == report["dispatch_options"][0],
            "unexpected compiler or dispatch profile")
    for key in ("lowering", "seed", "python", "solders", "z3"):
        require(ref[key] == report[key], f"changed {key}")
    # This compares the fixture digests (all recorded non-cost fields),
    # source and IR hashes, control ELF hashes, signed bytes and every CU.
    flow.match(ref, report, reference=True)
    for old, new in zip(frame.all_rows(ref), frame.all_rows(report), strict=True):
        require(old["test_bytes"] == new["base_bytes"], f"{new['name']}: different control size")
        if "rejected_wrong_writes" in old["verification"]:
            require(old["verification"]["rejected_wrong_writes"][1] ==
                    new["verification"]["rejected_wrong_writes"][0],
                    f"{new['name']}: different wrong-write control")
    before, after = ref["negative_control"], report["negative_control"]
    require(before["test_sha256"] == after["base_sha256"] and
            all(before[k] == after[k] for k in ("case", "wrong_source_sha256", "ir_sha256")) and
            before["rejected_by_oracle"] == after["rejected_by_oracle"] == 2,
            "changed negative control")
    for group, expected in CONTROL.items():
        metrics = report["summary"][group]
        actual = tuple(metrics[k] for k in ("programs", "cases", "accepted", "base_bytes", "base_cu"))
        require(actual == expected, f"{group}: expected #127 control {expected}, got {actual}")
    frame.check(report)


def top(rows):
    """Keep the size and execution rankings separate, without omitting regressions."""
    items = [dict(name=row["name"], bytes_saved=row["base_bytes"] - row["test_bytes"],
                  cu_saved=sum(c["base_cu"] - c["test_cu"] for c in row["cases"]),
                  cases=len(row["cases"])) for row in rows]
    return {key: sorted((item for item in items if item[key]),
                        key=lambda item: -abs(item[key]))[:5]
            for key in ("bytes_saved", "cu_saved")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path, help="flow-values.json from #127")
    args = parser.parse_args()
    raw = args.reference.read_bytes()
    ref = json.loads(raw)
    control, prior = pair(frame.PROFILES[1])
    require(dict(prior, wire_seeds=True, cpi_slots=True) == build_profile.CHECKED,
            "expected the #128 profile plus only wire seeds and CPI slot reuse")
    report = frame.compare((control, dict(build_profile.CHECKED)), pair(frame.ROUTES[1]))
    report["source_profile"] = build_profile.NAME
    report["reference"] = dict(revision=ref["revision"], sha256=digest(raw))
    report["largest_changes"] = dict(matrix=top(report["workloads"]), dispatch=top(report["dispatch"]),
                                     loops=top(report["loops"].values()))
    # Save failing evidence too. A cost increase in one transaction fails the gate.
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("operand_reuse", json.dumps(report["summary"], sort_keys=True), flush=True)
    print("largest_changes", json.dumps(report["largest_changes"], sort_keys=True), flush=True)
    compare_reference(ref, report)


if __name__ == "__main__":
    main()
