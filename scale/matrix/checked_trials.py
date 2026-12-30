"""Measure each option separately and their interaction on identical inputs."""
import argparse
import json
from pathlib import Path
import subprocess

from scale.matrix import unified as u
from scale.matrix.run import ROOT, require


PROFILES = {
    "relations": dict(u.TRIAL, quotient_relations=True),
    "reuse": dict(u.TRIAL, source_reuse=True),
    "together": dict(u.TRIAL, quotient_relations=True, source_reuse=True),
}
PRIOR = "3cb2a2462ebc49af16afe012b29dac45da4e4f28"
TRIALS = {
    "bounds": dict(PROFILES["together"], extended_bounds=True),
    "borrow": dict(PROFILES["together"], fused_borrow=True),
    "combined": dict(PROFILES["together"], extended_bounds=True, fused_borrow=True),
}


def check_reference(before, after):
    """A successful run must reproduce the same controls as unified.py."""
    for a, b in zip(before, after, strict=True):
        require((a["number"], a["source_sha256"], a["test_sha256"], a["verification"]) ==
                (b["number"], b["source_sha256"], b["base_sha256"],
                 {k: v for k, v in b["verification"].items() if k != "candidate_ir_sha256"}),
                f"{a['name']}: source, IR or control ELF changed")
        for x, y in zip(a["cases"], b["cases"], strict=True):
            require((x["tx_sha256"], x["success"], x["test_cu"]) ==
                    (y["tx_sha256"], y["success"], y["base_cu"]),
                    f"{a['name']}: changed input, outcome or CU")


def main(folder, extend=False):
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    ref = json.loads((folder / "unified.json").read_bytes())
    require(__debug__ and ref["revision"] == sha and ref["compile_program"]["test"] == u.TRIAL,
            "run the unified profile first, on the same revision with assertions enabled")
    frozen = json.loads((folder / "reference-113.json").read_bytes())
    require(frozen["revision"] == "dde90cf76ed637b6a69bcbff7d57d4ff9e291f60",
            "wrong reference compiler")
    for field in ("workloads", "peers", "loops", "negative_control", "compile_program",
                  "loop_lowering", "loop_control", "encode_typed"):
        require(ref[field] == frozen[field], f"unified {field} changed from pinned #113")
    totals = ref["summary"]["all"]
    require((totals["programs"], totals["test_bytes"], totals["test_cu"], totals["cases"])
            == (49, 144040, 84102, 278), "unexpected #113 reference")
    policies, control = PROFILES, u.TRIAL
    if extend:
        current = json.loads((folder / "together.json").read_bytes())
        ref = json.loads((folder / "prior/together.json").read_bytes())
        require(ref.pop("revision") == PRIOR and current.pop("revision") == sha,
                "wrong #114 or candidate checkout")
        control, policies = PROFILES["together"], TRIALS
        require(ref == current and ref["experiment"] == control, "disabled profiles differ from #114")
        totals = ref["summary"]["all"]
        require((totals["programs"], totals["test_bytes"], totals["test_cu"], totals["cases"])
                == (49, 143784, 83977, 278), "unexpected #114 reference")
    archive = json.loads((u.word_small.PEERS / "expected.json").read_bytes())
    pins = {k: v["test_sha256"] for k, v in ref["peers"].items()}
    regressions = []
    for label, policy in policies.items():
        options = (control, policy)
        rows = u.matrix(archive, options)
        peers = u.peers(archive, options, pins)
        loops = u.loops(options)
        all_rows = [*rows, *peers.values(), *loops.values()]
        check_reference([*ref["workloads"], *(ref["peers"][k] for k in peers),
                         *(ref["loops"][k] for k in loops)], all_rows)
        stats = {k: u.metrics(v) for k, v in (("simple", rows[:20]), ("medium", rows[20:40]),
                                              ("advanced", rows[40:]), ("all", rows))}
        report = dict(revision=sha, control=control, experiment=policy, lowering=u.word_small.LOWERING,
                      summary=stats, workloads=rows, peers=peers, loops=loops,
                      negative_control=u.negative_control(options))
        if extend:
            report.update(prior=PRIOR)
            for r in all_rows:
                if r["test_sha256"] != r["base_sha256"]:
                    print(label, "changed", r["name"], "bytes", r["base_bytes"], r["test_bytes"],
                          "CU", sum(c["base_cu"] for c in r["cases"]), sum(c["test_cu"] for c in r["cases"]))
        (folder / (label + ".json")).write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
        print(label, "standalone", json.dumps(stats["all"], sort_keys=True), flush=True)
        regressions.extend((label, r["name"]) for r in all_rows if r["decision"] == "retain")
    require(not regressions, f"size or per-case CU regressions: {regressions}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--extend", action="store_true")
    args = parser.parse_args()
    main(args.folder, args.extend)
