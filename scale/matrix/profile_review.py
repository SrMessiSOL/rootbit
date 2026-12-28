"""Compare dispatch and permissions separately. Only a qualification run rejects a hold."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from scale.matrix import lean
from scale.matrix.lean_profiles import delta


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def positive(value):
    return type(value) is int and value > 0


def check_inputs(rows, count):
    ids = [(r["initial_sha256"], r["tx_sha256"]) for r in rows]
    require(len(ids) == len(set(ids)) == count and
            all(re.fullmatch("[0-9a-f]{64}", s) for pair in ids for s in pair)
            and all(positive(r["rootbit_cu"]) and positive(r["lean_cu"]) for r in rows),
            "incomplete, repeated or invalid signed probe")


def compare_probes(old, new, count):
    for rows in (old, new):
        check_inputs(rows, count)
    # Include reference CU, status, error index and all cohort-specific metadata.
    for a, b in zip(old, new, strict=True):
        require(a == dict(b, rootbit_cu=a["rootbit_cu"]), "different signed probes")
    return delta([r["rootbit_cu"] for r in old], [r["rootbit_cu"] for r in new])


def check_permissions(rows, entry, terminal):
    require(entry["exact"] == 852 and entry.get("readonly") == 14 and terminal["exact"] == 866
            and terminal["prior_sha256"] == entry["sha256"], "invalid permission control")
    check_inputs(terminal["readonly"] + terminal["additional"], 105)
    require(len(terminal["readonly"]) == 14, "missing permission evidence")
    controls = []
    penalties = []
    for row, a, b in zip(rows, entry["original_cu"], terminal["original_cu"], strict=True):
        if b > a:
            require(row["group"] == "readonly", "permission regression outside the changed errors")
            penalties.append(row["label"])
        if row["group"] == "readonly":
            controls.append((row["label"], row["initial_sha256"], row["tx_sha256"], row["lean_cu"], a, b))
    require(controls == [(r["case"], r["initial_sha256"], r["tx_sha256"], r["lean_cu"],
                          r["base_cu"], r["rootbit_cu"]) for r in terminal["readonly"]],
            "unbound permission replay")
    return penalties


def decision(steps):
    blocked = [name for name, step in steps.items()
               if step["higher"] or step.get("after", 0) > step.get("before", 0)]
    return dict(blocked=blocked, decision="hold" if blocked else "eligible for independent review")


def assess(data, revision):
    """Recheck the pinned workload. Signed execution and ELF validation run in the producer."""
    lean.matrix_row(data, revision)
    exact = data["linked_profiles"][-1]["grouped"]
    compact = exact["shared"]
    fixed = compact["fixed_permissions"]
    final = compact["permissions"]
    rows = data["cases"]
    variants = dict(fixed_entry=exact, shared_entry=compact, fixed_terminal=fixed, shared_terminal=final)
    images = {}
    for name, phase in variants.items():
        costs = phase["original_cu"]
        require(len(costs) == len(rows) and all(map(positive, costs)) and positive(phase["size"])
                and re.fullmatch("[0-9a-f]{64}", phase["sha256"]), "incomplete image costs")
        committed = sum(cost for r, cost in zip(rows, costs) if r["group"] == "commit")
        images[name] = dict(sha256=phase["sha256"], size=phase["size"], exact=phase["exact"],
                            commit_cu=committed, rejection_cu=sum(costs)-committed)
    require(len({p["sha256"] for p in variants.values()}) == 4, "duplicate profile")
    check_inputs(compact["extended"], 36)
    fixed_penalties = check_permissions(rows, exact, fixed)
    penalties = check_permissions(rows, compact, final)
    steps = {}
    for name, before, after in (("shared", exact, compact), ("permissions", compact, final),
                                ("fixed_permissions", exact, fixed), ("same_permissions", fixed, final),
                                ("combined", exact, final)):
        changes = delta(before["original_cu"], after["original_cu"])
        if name not in ("combined", "same_permissions"):
            require(after["change"] == changes, "profile cost drift")
        steps[name] = dict(before=before["size"], after=after["size"], **changes)

    for key, n in (("arity", 41), ("lifecycle", 48), ("additional", 25)):
        direct = fixed["trades" if key == "additional" else key]
        # The producer places the terminal shared trade histories on compact.
        steps[key] = compare_probes(exact[key], compact[key], n)
        require(steps[key] == compact["changes"][key], "trade cost drift")
        steps["fixed_"+key] = compare_probes(exact[key], direct, n)
        steps["terminal_"+key] = compare_probes(direct, compact[key], n)
    steps["permission_probes"] = compare_probes(fixed["additional"], final["additional"], 91)
    for variant in (compact, fixed):
        ninth, = [r for r in variant["arity"] if not r["prior"] and r["requested"] == 9]
        require(ninth["rootbit_invalid_argument_at"] == ninth["lean_invalid_argument_at"] == 0
                and ninth["rootbit_cu"] <= ninth["lean_cu"], "position capacity regression")
    return dict(revision=revision, control=exact["sha256"], candidate=final["sha256"],
                images=images, steps=steps, permission_penalties=penalties,
                fixed_permission_penalties=fixed_penalties, **decision(steps))


def save(folder, revision):
    evidence = (folder/"lean-scan.json").read_bytes()
    result = assess(json.loads(evidence), revision)
    result["evidence_sha256"] = sha256(evidence).hexdigest()
    lines = ["## Experimental profile review", "", f'Decision **{result["decision"]}**', "",
             f'Revision {revision}. Compare the same 866 histories. The entry policy has 14 '
             'different first errors. Compare fixed_terminal and shared_terminal to isolate '
             'route sharing at matching permissions. Three unsupported histories stay excluded.', "",
             "| Image | Bytes | Exact | Success CU | Rejection CU |",
             "|---|---:|---:|---:|---:|"]
    for name, r in result["images"].items():
        lines.append(f'| {name} | {r["size"]} | {r["exact"]} | {r["commit_cu"]} | {r["rejection_cu"]} |')
    lines.extend(["", "Cost increases on any measured path or image hold the combined experiment. "
                  "The first five comparisons reuse the same histories. The remaining rows show "
                  "separate probes. Never sum overlapping comparisons. Only independent review "
                  "can follow a clean result. Compute exhaustion remains outside the claim.", "",
                  "| Comparison | Cases | Lower | Higher | Net CU | Worst increase |",
                  "|---|---:|---:|---:|---:|---:|"])
    for key, item in result["steps"].items():
        lines.append(f'| {key} | {item["cases"]} | {item["lower"]} | {item["higher"]} | '
                     f'{item["delta"]:+d} | {max(0, item["worst"])} |')
    (folder/"profile-review.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf8")
    (folder/"profile-review.md").write_text("\n".join(lines)+"\n", encoding="utf8")
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--expect", help="Expected full Git revision of this checkout and replay")
    cli.add_argument("--require-eligible", action="store_true",
                     help="Fail on hold. Never promotes a profile or authorizes release.")
    args = cli.parse_args(argv)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=lean.ROOT, text=True).strip()
    if args.expect is not None:
        require(head == args.expect, "unexpected checkout revision")
    dirty = lean.dirty(lean.ROOT)
    if args.require_eligible:
        require(args.expect and not dirty, "qualification requires a clean pinned checkout")
    result = save(args.out, head + ("+local" if dirty else ""))
    print(result["decision"])
    if args.require_eligible and result["decision"] != "eligible for independent review":
        raise SystemExit("Profile held: " + ", ".join(result["blocked"]))


if __name__ == "__main__":
    main()
