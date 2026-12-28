"""Measure readiness for review without changing any compiler defaults."""
import argparse
from collections import Counter
import json
from pathlib import Path

from scale.matrix.lean_profiles import delta


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def assess(data):
    """The matrix producer already validates the signed outcomes and ELF bindings."""
    exact = data["linked_profiles"][-1]["grouped"]
    compact = exact["shared"]
    final = compact["permissions"]
    rows = data["cases"]
    require(Counter(r["group"] for r in rows) ==
            {"commit": 386, "rollback": 444, "absent": 22, "readonly": 14}, "incomplete control")
    require(final["exact"] == 866 and len(final["additional"]) == 91 and len(compact["extended"]) == 36
            and final["prior_sha256"] == compact["sha256"], "missing signed comparisons")
    for phase in (exact, compact, final):
        costs = phase["original_cu"]
        require(len(costs) == len(rows) and all(type(c) is int and c > 0 for c in costs)
                and 0 < phase["size"] and len(phase["sha256"]) == 64, "incomplete image costs")
    require(len({p["sha256"] for p in (exact, compact, final)}) == 3, "duplicate profile")
    steps = {}
    for name, before, after in (("shared", exact, compact), ("permissions", compact, final),
                                ("combined", exact, final)):
        changes = delta(before["original_cu"], after["original_cu"])
        if name != "combined":
            require(after["change"] == changes, "profile cost drift")
        steps[name] = dict(before=before["size"], after=after["size"], **changes)
    penalties = []
    for row, base, cost in zip(rows, compact["original_cu"], final["original_cu"], strict=True):
        if cost > base:
            require(row["group"] == "readonly", "permission regression outside the changed errors")
            penalties.append(row["label"])
    require(len(final["readonly"]) == 14, "missing permission evidence")
    controls = [(r, a, b) for r, a, b in zip(rows, compact["original_cu"], final["original_cu"], strict=True)
                if r["group"] == "readonly"]
    for (r, a, b), probe in zip(controls, final["readonly"], strict=True):
        require((r["label"], r["initial_sha256"], r["tx_sha256"], a, b) ==
                (probe["case"], probe["initial_sha256"], probe["tx_sha256"], probe["base_cu"], probe["rootbit_cu"]),
                "unbound permission replay")
    for key, n in (("arity", 41), ("lifecycle", 48), ("additional", 25)):
        old, new = exact[key], compact[key]
        require(len(old) == len(new) == n and
                all((a["initial_sha256"], a["tx_sha256"], a["lean_cu"]) ==
                    (b["initial_sha256"], b["tx_sha256"], b["lean_cu"])
                    for a, b in zip(old, new, strict=True)), "different trade inputs")
        steps[key] = delta([r["rootbit_cu"] for r in old], [r["rootbit_cu"] for r in new])
        require(steps[key] == compact["changes"][key], "trade cost drift")
    ninth, = [r for r in compact["arity"] if not r["prior"] and r["requested"] == 9]
    require(ninth["rootbit_invalid_argument_at"] == ninth["lean_invalid_argument_at"] == 0
            and ninth["rootbit_cu"] <= ninth["lean_cu"], "position capacity regression")
    blocked = [key for key, change in steps.items() if change["higher"]]
    if final["size"] > exact["size"]:
        blocked.append("size")
    return dict(revision=data["revision"], control=exact["sha256"], candidate=final["sha256"],
                steps=steps, permission_penalties=penalties, blocked=blocked,
                decision="hold" if blocked else "eligible for independent review")


def save(folder):
    result = assess(json.loads((folder/"lean-scan.json").read_text(encoding="utf8")))
    lines = ["## Experimental profile review", "", f'Decision **{result["decision"]}**', "",
             "Compare costs per history. Shared dispatch and transfer permissions are sequential steps. "
             "Combined uses the same 866 inputs. The last three rows compare separate trade probes. "
             "A rise in any measured path blocks automatic promotion. Passing this check only qualifies "
             "a profile for independent review. Compute exhaustion remains outside the claim.", "",
             "| Comparison | Cases | Lower | Higher | Net CU | Worst increase |",
             "|---|---:|---:|---:|---:|---:|"]
    for key, item in result["steps"].items():
        lines.append(f'| {key} | {item["cases"]} | {item["lower"]} | {item["higher"]} | '
                     f'{item["delta"]:+d} | {max(0, item["worst"])} |')
    (folder/"profile-review.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf8")
    (folder/"profile-review.md").write_text("\n".join(lines)+"\n", encoding="utf8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", required=True, type=Path)
    save(cli.parse_args().out)
