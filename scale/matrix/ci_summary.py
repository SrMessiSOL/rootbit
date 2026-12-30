"""Join the five CI replay artifacts from one checkout. No compiler imports."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import subprocess


CORE = dict(compact_math=True, register_alloc=True, typed_ranges=True, word_proofs=True)
PEER = dict(CORE, private_spills=True, path_bounds=True, bounded_ratios=True,
            compact_ratios=True, field_ranges=True, wide_ratio=True)
BOTH = dict(PEER, scalar_cleanup=True, relational_bounds=True)
FLAGS = dict(base=[False, False], scalar=[True, False], relational=[False, True], both=[True, True])
POLICIES = {
    "scalar": CORE,
    "isolated": [dict(CORE, fixed_layout=False), dict(CORE, fixed_layout=True)],
    "incremental": [dict(BOTH, fixed_layout=False), dict(BOTH, fixed_layout=True)],
    "all": [dict(PEER, scalar_cleanup=False, relational_bounds=False, fixed_layout=False),
            dict(BOTH, fixed_layout=True)],
}
SCOPE = ("Staking uses distribution (30) and pool deposits (43). Lending uses reserve "
         "conversion (45). Trading uses limit orders (26), swaps (46) and matching (48). "
         "Portfolio stress (49) covers risk arithmetic only. Timelock (40) models delayed "
         "transfers only. These local fixtures exclude Percolator Core, a full escrow, "
         "deployed staking and external protocol parity.")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(raw):
    return sha256(raw).hexdigest()


def image(size, sha):
    require(type(size) is int and size > 0 and re.fullmatch("[0-9a-f]{64}", sha), "invalid ELF metadata")
    return size, sha


def pair(base, candidate):
    delta = [b - a for a, b in zip(base, candidate, strict=True)]
    return dict(count=len(delta), base=sum(base), candidate=sum(candidate),
                reduced=sum(d < 0 for d in delta), equal=delta.count(0),
                increased=sum(d > 0 for d in delta), max_increase=max([0] + delta))


def totals(images, cases):
    # Each cost tuple contains the workload, case identifier, outcome and two CU values.
    require(all(type(v) is int and v > 0 for row in cases for v in row[-2:]), "invalid CU")
    result = {"elf": pair([a for _, a, b in images], [b for _, a, b in images])}
    for group, outcome in (("cu", None), ("success", True), ("rejected", False)):
        rows = [r for r in cases if outcome is None or r[2] is outcome]
        require(rows, "missing " + group)
        result[group] = pair([r[3] for r in rows], [r[4] for r in rows])
    result["regressions"] = [
        dict(workload=n, unit="bytes", delta=b-a) for n, a, b in images if b > a
    ] + [dict(workload=n, case=k, success=ok, unit="CU", delta=b-a)
         for n, k, ok, a, b in cases if b > a]
    return result


def matrix(name, data, versions, shared):
    require(data["profiles"] == POLICIES[name], name + " profile mismatch")
    for key in (["solders"] if name == "scalar" else versions):
        require(data[key] == versions[key], name + " version mismatch for " + key)
    rows = data["workloads"]
    require([r["number"] for r in rows] == list(range(1, 50)), name + " workload coverage")
    require(len({r["source_sha256"] for r in rows}) == 49, name + " duplicate source")
    images, cases, fingerprints = [], [], {"base": [], "test": []}
    for row in rows:
        n, calls = row["number"], row["cases"]
        tag = f"{name} workload {n}"
        path = Path(row["path"]).resolve()
        require(path.is_relative_to(Path.cwd()) and digest(path.read_bytes()) == row["source_sha256"],
                tag + " source differs from checkout")
        require({c["success"] for c in calls} == {True, False}, tag + " outcome coverage")
        require(len({(c["label"], c["tx_sha256"], c["initial_sha256"]) for c in calls}) == len(calls),
                tag + " duplicate case")
        for side in fingerprints:
            elf = image(row[side + "_bytes"], row[side + "_sha256"])
            fingerprints[side].append((elf, [c[side + "_cu"] for c in calls]))
        images.append((n, row["base_bytes"], row["test_bytes"]))
        for idx, c in enumerate(calls):
            receipt = {k: c[k] for k in ("label", "tx_sha256", "initial_sha256", "state_sha256",
                                          "success", "custom", "fee")}
            expect = (row["name"], row["path"], row["source_sha256"], receipt)
            require(shared.setdefault((n, idx), expect) == expect, tag + f" unmatched receipt {idx}")
            require(all(re.fullmatch("[0-9a-f]{64}", c[k]) for k in
                        ("tx_sha256", "initial_sha256", "state_sha256")), tag + " invalid digest")
            require(c["success"] is (c["custom"] is None) and c["fee"] == 10000, tag + " status or fee")
            if not c["success"]:
                require(type(c["custom"]) is int and c["initial_sha256"] == c["state_sha256"],
                        tag + " invalid rollback")
            cases.append((n, c["label"], c["success"], c["base_cu"], c["test_cu"]))
    require(len(cases) == len(shared) == 278, name + " case coverage")
    result = totals(images, cases)
    expected = dict(cheaper=result["cu"]["reduced"], equal=result["cu"]["equal"],
                    slower=result["cu"]["increased"], smaller=result["elf"]["reduced"],
                    larger=result["elf"]["increased"])
    require(all(data[k] == v for k, v in expected.items()), name + " inconsistent totals")
    return result, fingerprints


def holdout(rows):
    labels = ["reservation", "meter", "explicit_else", "reordered"]
    require([r["program"] for r in rows] == labels, "holdout coverage")
    images, costs = {k: [] for k in FLAGS}, {k: [] for k in FLAGS}
    for row in rows:
        name, profiles = row["program"], row["profiles"]
        require(row["options"] == PEER and row["seed"] == 30261 and set(profiles) == set(FLAGS),
                name + " policy or seed")
        require(re.fullmatch("[0-9a-f]{64}", row["source_sha256"]), name + " source")
        base = profiles["base"]
        require(len(base["cases"]) == 58, name + " case count")
        for key, flags in FLAGS.items():
            current = profiles[key]
            require(current["flags"] == flags, name + " flags")
            size, _ = image(current["elf_bytes"], current["elf_sha256"])
            images[key].append((name, base["elf_bytes"], size))
            for idx, (a, b) in enumerate(zip(base["cases"], current["cases"], strict=True)):
                tag = f"{name} {key} case {idx}"
                require(all(a[k] == b[k] for k in ("calls", "tx", "before", "after", "error", "fee")),
                        tag + " mismatched receipt")
                require(re.fullmatch("[0-9a-f]{64}", a["tx"]) and a["fee"] == (5000 if idx == 3 else 10000),
                        tag + " transaction or fee")
                if a["error"] is not None:
                    i, code = a["error"]
                    require(0 <= i < len(a["calls"]) and type(code) is int and a["before"] == a["after"],
                            tag + " invalid rollback")
                if idx in (2, 3):
                    require(a["error"] == ([0, 3] if idx == 3 else [1, 843 if name in labels[::2] else 853]),
                            tag + " first error")
                costs[key].append((name, idx, a["error"] is None, a["cu"], b["cu"]))
    return {"holdout " + k: totals(images[k], costs[k]) for k in FLAGS if k != "base"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="directory of raw CI results")
    out = parser.parse_args().out
    revision = os.environ["EVIDENCE_SHA"]
    require(re.fullmatch("[0-9a-f]{40}", revision) and
            revision == subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "EVIDENCE_SHA differs from checkout")
    versions = dict(python=platform.python_version(), solders=version("solders"), z3=version("z3-solver"))
    files, shared, stats, fingerprints = {}, {}, {}, {}

    def read(name):
        raw = (out / name).read_bytes()
        files[name] = digest(raw)
        return raw

    for name in POLICIES:
        data = json.loads(read(name + ".json"))
        stats[name], fingerprints[name] = matrix(name, data, versions, shared)
    for a, b, side in (("scalar", "isolated", "base"), ("incremental", "all", "test")):
        require(fingerprints[a][side] == fingerprints[b][side], f"{a} and {b} disagree on {side} ELF or CU")
    stats.update(holdout([json.loads(line) for line in read("holdout.jsonl").splitlines() if line.strip()]))
    report = dict(schema=1, revision=revision, versions=versions, input_sha256=files,
                  scope=SCOPE, comparisons=stats)
    (out / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf8")
    print("## Rootbit compiler evidence\n")
    print(f"`{revision}` · Python {versions['python']} · solders {versions['solders']} · Z3 {versions['z3']}\n")
    print("Each row compares identical signed inputs. The four matrix rows reuse 49 models and 278 cases. "
          "Holdouts reuse two programs and two source variants across 232 cases per profile.\n")
    print("| Comparison | ELF bytes | Total CU | Success CU | Reject CU | Lower / tied / higher CU | Larger ELFs |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    failed = []
    for name, s in stats.items():
        cu = s["cu"]
        columns = [f"{s[k]['base']:,} → {s[k]['candidate']:,}" for k in ("elf", "cu", "success", "rejected")]
        print("|", name, "|", " | ".join(columns), "|",
              f"{cu['reduced']} / {cu['equal']} / {cu['increased']} | {s['elf']['increased']} |")
        for r in s["regressions"]:
            failed.append(f"{name}, workload {r['workload']}, case {r.get('case', 'ELF')}, +{r['delta']} {r['unit']}")
    print("\nScalar and isolated layout share the basic baseline. Incremental layout starts with both scalar "
          "passes enabled. All three passes share the same final ELF and CU as incremental layout. "
          "Holdouts compare each scalar option and their combination with both disabled.\n")
    print(SCOPE + "\n\nThe five raw files contain source, ELF and transaction hashes. "
          "See `summary.json` for their SHA-256 digests and per-outcome counts.")
    if failed:
        print("\n### Regressions\n")
        for message in failed[:10]:
            print("-", message)
        raise SystemExit(f"{len(failed)} regressions. See summary.json for all cases.")


if __name__ == "__main__":
    main()
