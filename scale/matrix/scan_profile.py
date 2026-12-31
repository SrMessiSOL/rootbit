"""Replay dispatch profiles on signed one-account programs in Actions.

Keep accounts-first history separate. Compare only profiles with the same
decode-first ABI when attributing scan, operand and final branch savings.
"""
import argparse
from importlib.metadata import version
import json
from pathlib import Path
import platform
import subprocess

from rb.build_profile import SCAN_DISPATCH as DISPATCH  # Preserve the #129 experiment.
from scale.matrix import frame_values as frame, operand_reuse
from scale.matrix.run import ROOT, require
from tests import test_frame_examples as examples


FLOW, REUSE = operand_reuse.pair(frame.ROUTES[1])
OPTIONS = {
    "legacy127": FLOW,
    "legacy128": REUSE,
    "decode": dict(FLOW, decode_first=True),
    "scan": dict(FLOW, decode_first=True, compact_scan=True),
    "operand": dict(REUSE, decode_first=True),
    "combined": dict(REUSE, decode_first=True, compact_scan=True),
    "candidate": dict(DISPATCH),
}
# Each pair uses the original signed receipt and deliberately wrong write oracle.
# Rebuild combined twice to join the two independent comparisons.
PAIRS = (("legacy127", "legacy128"), ("decode", "scan"),
         ("operand", "combined"), ("combined", "candidate"))
EDGES = (("decode", "scan"), ("decode", "operand"), ("scan", "combined"),
         ("operand", "combined"), ("combined", "candidate"), ("decode", "candidate"))
# Per-program accounts-first results from #128 Actions job 163661142028.
PINS = {"vault_deposit": (9720, 101131), "weighted_payout": (8832, 72364)}


def replay(name, *fixture):
    builds, costs = {}, {}
    reference = None
    for pair in PAIRS:
        row = frame.dispatch(name, *fixture, options=tuple(OPTIONS[k] for k in pair))
        verification = row["verification"]
        if reference is None:
            reference = row
        # The fixture digest includes all recorded non-cost receipt fields,
        # signed messages, account bytes, error indices and fees.
        require(row["fixture"] == reference["fixture"] and
                verification["ir_sha256"] == reference["verification"]["ir_sha256"],
                f"{name}: different signed cases, outcomes or IR")
        for i, (key, mode) in enumerate(zip(pair, ("base", "test"), strict=True)):
            cu = [c[mode + "_cu"] for c in row["cases"]]
            info = dict(elf_bytes=row[mode + "_bytes"], elf_sha256=row[mode + "_sha256"],
                        rejected_wrong_write_sha256=verification["rejected_wrong_writes"][i],
                        cu=sum(cu))
            if key in builds:
                require(info == builds[key] and cu == costs[key], f"{name}: unstable {key} replay")
            builds[key], costs[key] = info, cu

    cases = []
    for i, receipt in enumerate(reference["cases"]):
        case = {k: v for k, v in receipt.items() if k not in ("base_cu", "test_cu", "delta")}
        case["cu"] = {key: values[i] for key, values in costs.items()}
        cases.append(case)
    return dict(name=name, tag=reference["number"], source_sha256=reference["source_sha256"],
                ir_sha256=reference["verification"]["ir_sha256"], fixture=reference["fixture"],
                builds=builds, cases=cases)


def summarize(rows):
    cases = [case for row in rows for case in row["cases"]]
    totals = {key: {field: sum(r["builds"][key][field] for r in rows) for field in ("elf_bytes", "cu")}
              for key in OPTIONS}
    changes = []
    for old, new in EDGES:
        delta = [case["cu"][old] - case["cu"][new] for case in cases]
        changes.append(dict(control=old, trial=new, cu_saved=sum(delta),
                            bytes_saved=totals[old]["elf_bytes"] - totals[new]["elf_bytes"],
                            cheaper=sum(d > 0 for d in delta), tied=delta.count(0),
                            slower=sum(d < 0 for d in delta)))
    return dict(programs=len(rows), cases=len(cases), accepted=sum(c["success"] for c in cases),
                rejected=sum(not c["success"] for c in cases), totals=totals, changes=changes)


def check(rows, summary):
    legacy = summary["totals"]["legacy127"]
    require((summary["programs"], summary["cases"], summary["accepted"],
             legacy["elf_bytes"], legacy["cu"]) == operand_reuse.CONTROL["dispatch"],
            "unexpected #127 dispatch control")
    for row in rows:
        name, builds = row["name"], row["builds"]
        old = builds["legacy128"]
        require((old["elf_bytes"], old["cu"]) == PINS[name], f"{name}: unexpected #128 control")
        for base, trial in (PAIRS[0], *EDGES):
            require(builds[base]["elf_bytes"] >= builds[trial]["elf_bytes"],
                    f"{name}: ELF grew from {base} to {trial}")
        require(builds["combined"]["elf_bytes"] - builds["candidate"]["elf_bytes"] == 8,
                f"{name}: expected one fewer jump")
        for case in row["cases"]:
            label = f"{name} {case['name']}"
            cu = case["cu"]
            for base, trial in (PAIRS[0], *EDGES):
                require(cu[base] >= cu[trial], f"{label}: CU grew from {base} to {trial}")
            # One full account and one admitted handler per attempted instruction.
            # A late failure still pays for all preceding instructions.
            calls = len(case["messages"]) if case["success"] else case["error"][0] + 1
            require(cu["decode"] - cu["scan"] == cu["operand"] - cu["combined"] == 2 * calls,
                    f"{label}: unexpected scan saving")
            require(cu["combined"] - cu["candidate"] == calls, f"{label}: unexpected branch saving")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    require(__debug__, "assertions required for the VM oracles")
    require(OPTIONS["candidate"] == dict(OPTIONS["combined"], arity_fallthrough=True),
            "dispatch profile differs from #128 plus scan and final branch")
    rows = [
        replay("vault_deposit", 7, examples.DEPOSIT, examples.DEPOSIT.replace("+ minted", "+ amount"),
               examples.deposit, (16, 16), examples.DEPOSITS),
        replay("weighted_payout", 8, examples.PAYOUT, examples.PAYOUT.replace("+ paid", "+ grant"),
               examples.payout, (8, 16, 16, 8), examples.PAYOUTS),
    ]
    summary = summarize(rows)
    report = dict(revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  python=platform.python_version(), solders=version("solders"), seed=examples.SEED,
                  options=OPTIONS, summary=summary, dispatch=rows)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("scan_profile", json.dumps(summary, sort_keys=True), flush=True)
    check(rows, summary)


if __name__ == "__main__":
    main()
