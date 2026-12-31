"""Cross-revision generality gate for three pre-existing independent programs.

No Percolator inputs, dispatch IDs, heuristics or generated oracle. The
baseline and candidate run identical checked-in programs and expectations.
The strict policy here is for verifier-only changes; an optimization policy
can allow changed ELF and non-increasing per-case CU/size. Profiles remain
separate, and a behavior difference cannot be offset by a cost reduction.
"""
import argparse
from hashlib import sha256
from importlib import import_module
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import sys

SUITES = {
    "governance": (50, ("governance.root", "governance_finalize.root")),
    "lending": (48, ("lending.root",)),
    "token_transfer": (32, ("token_transfer.root",)),
}
ROOT_FILES = ("tools/check_bundle.py", "tools/check_writes.py",
              "rb/checks/check_bundle.py", "rb/checks/check_writes.py",
              "scale/matrix/frames.py", "tests/test_matrix_governance.py",
              "tests/test_matrix_lending.py", "tests/test_matrix_token_transfer.py",
              "tools/security/litesvm.lock", "tools/security/z3.lock")


def snapshot(root):
    root = root.resolve()
    sys.path.insert(0, str(root))
    import rb
    if root not in Path(rb.__file__).resolve().parents:
        raise ValueError("compiler import outside selected revision")
    hashes = {p: sha256((root / p).read_bytes()).hexdigest() for p in ROOT_FILES}
    reports = {}
    for name, (count, sources) in SUITES.items():
        for filename in (name + ".py", *sources):
            path = "scale/matrix/" + filename
            hashes[path] = sha256((root / path).read_bytes()).hexdigest()
        module = import_module("scale.matrix." + name)
        if root not in Path(module.__file__).resolve().parents:
            raise ValueError("oracle import outside selected revision")
        report = module.measure()
        if len(report["cases"]) != count:
            raise ValueError(f"{name}: expected {count} cases, got {len(report['cases'])}")
        reports[name] = report
    return dict(revision=subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"],
                                                 text=True).strip(),
                solver=version("z3-solver"), vm=version("solders"),
                oracle_sha256=hashes, reports=reports)


def case_key(row):
    return (row.get("group"), row["label"], row.get("step"))


def separate(report, name):
    result = {}
    for row in report["cases"]:
        item = dict(row)
        key = case_key(item)
        if key in result:
            raise ValueError(f"{name}: duplicated case {key}")
        if name == "token_transfer":
            costs = item.pop("profiles")
            # Reference cost is observable evidence, not an optimized program.
            if item.pop("rootbit_cu") != costs["standard"]:
                raise ValueError("inconsistent standard CU")
        else:
            costs = item.pop("cu")
        result[key] = (item, costs)
    return result


def compare(old, new, *, mode="identical"):
    if mode not in ("identical", "nonregression"):
        raise ValueError("unknown review policy")
    for field in ("oracle_sha256", "solver", "vm"):
        if old[field] != new[field]:
            raise ValueError(f"changed {field}; review and freeze independently before comparison")
    if set(old["reports"]) != set(SUITES) or set(new["reports"]) != set(SUITES):
        raise ValueError("missing program")
    problems, summaries = [], {}
    for name, (count, _) in SUITES.items():
        a, b = old["reports"][name], new["reports"][name]
        before, after = separate(a, name), separate(b, name)
        if len(before) != count or before.keys() != after.keys():
            raise ValueError(f"{name}: changed case inventory")
        if a["builds"].keys() != b["builds"].keys():
            raise ValueError(f"{name}: changed profile inventory")
        for field in set(a) | set(b):
            if field not in ("builds", "cases") and a.get(field) != b.get(field):
                problems.append(f"{name}: changed report field {field}")
        totals = {}
        for profile, build in a["builds"].items():
            other = b["builds"][profile]
            if mode == "identical" and build != other:
                problems.append(f"{name}/{profile}: changed build evidence")
            if mode == "nonregression" and (build.get("options") != other.get("options")
                                           or any(build.get(k) != other.get(k) for k in
                                               ("decode_first", "compact_math", "compact_scan"))):
                problems.append(f"{name}/{profile}: changed compiler options")
            if other["elf_bytes"] > build["elf_bytes"]:
                problems.append(f"{name}/{profile}: larger ELF")
            totals[profile] = dict(elf_before=build["elf_bytes"], elf_after=other["elf_bytes"],
                                   sha_before=build["sha256"], sha_after=other["sha256"],
                                   success_before=0, success_after=0,
                                   rejection_before=0, rejection_after=0,
                                   slower=0, faster=0)
        for key, (receipt, costs) in before.items():
            new_receipt, new_costs = after[key]
            if receipt != new_receipt:
                problems.append(f"{name}/{key}: changed receipt")
            if costs.keys() != totals.keys() or new_costs.keys() != totals.keys():
                raise ValueError(f"{name}/{key}: missing cost profile")
            group = "success" if receipt["error"] is None else "rejection"
            for profile, cu in costs.items():
                nxt = new_costs[profile]
                if type(cu) is not int or type(nxt) is not int or min(cu, nxt) <= 0:
                    raise ValueError("invalid CU")
                totals[profile][group + "_before"] += cu
                totals[profile][group + "_after"] += nxt
                totals[profile]["slower"] += int(nxt > cu)
                totals[profile]["faster"] += int(nxt < cu)
                if nxt > cu or mode == "identical" and nxt != cu:
                    problems.append(f"{name}/{key}/{profile}: CU {cu} -> {nxt}")
        accepted = sum(row["error"] is None for row, _ in before.values())
        summaries[name] = dict(cases=count, accepted=accepted, rejected=count-accepted, profiles=totals)
    return dict(status="passed" if not problems else "failed",
                policy=mode, baseline=old["revision"], candidate=new["revision"],
                programs=summaries, differences=problems)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    s = sub.add_parser("snapshot")
    s.add_argument("root", type=Path)
    s.add_argument("out", type=Path)
    c = sub.add_parser("compare")
    c.add_argument("baseline", type=Path)
    c.add_argument("candidate", type=Path)
    c.add_argument("out", type=Path)
    c.add_argument("--mode", choices=("identical", "nonregression"), default="identical")
    args = p.parse_args()
    if args.action == "snapshot":
        result = snapshot(args.root)
    else:
        result = compare(json.loads(args.baseline.read_text()), json.loads(args.candidate.read_text()),
                         mode=args.mode)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    if args.action == "compare":
        print(json.dumps(result, indent=2))
        if result["status"] != "passed":
            raise SystemExit(1)


if __name__ == "__main__":
    main()
