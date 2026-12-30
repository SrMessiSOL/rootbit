"""CI-only comparison against #101 with identical peer options."""
import argparse
import json
from pathlib import Path
import platform
from importlib.metadata import version

from rb import ir
from rb.compiler import compile_program
from scale.matrix.run import ROOT, inputs, measure_pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    policy = dict(compact_math=True, register_alloc=True, typed_ranges=True,
                  private_spills=True, word_proofs=True, path_bounds=True,
                  bounded_ratios=True, compact_ratios=True, field_ranges=True,
                  wide_ratio=True, scalar_cleanup=True, relational_bounds=True, fixed_layout=True)
    profiles = [dict(policy, result_words=flag) for flag in (False, True)]
    rows = []
    for p in inputs(set(range(1, 50))):
        source = (ROOT / p.path).read_bytes()
        blob = ir.encode(source.decode("utf8"))
        images = [compile_program(blob, **opts)[0] for opts in profiles]
        for opts, image in zip(profiles, images, strict=True):
            if compile_program(blob, **opts)[0] != image:
                raise ValueError(f"ELF not repeatable for {p.name}")
        rows.append(measure_pair(p, source, images, {}))
    costs = [c["test_cu"] - c["base_cu"] for r in rows for c in r["cases"]]
    report = dict(profiles=profiles, python=platform.python_version(), solders=version("solders"),
                  z3=version("z3-solver"), workloads=rows, cases=len(costs),
                  cheaper=sum(d < 0 for d in costs), equal=costs.count(0),
                  slower=sum(d > 0 for d in costs),
                  smaller=sum(r["test_bytes"] < r["base_bytes"] for r in rows),
                  larger=sum(r["test_bytes"] > r["base_bytes"] for r in rows))
    improved = [r["number"] for r in rows if r["test_bytes"] < r["base_bytes"]
                or any(c["test_cu"] < c["base_cu"] for c in r["cases"])]
    report["threshold"] = dict(required=2, improved=improved,
                               status="passed" if len(improved) >= 2 else "failed")
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf8")
    print({k: v for k, v in report.items() if k != "workloads"})
    if ([r["number"] for r in rows] != list(range(1, 50)) or len(costs) != 278 or
            any({c["success"] for c in r["cases"]} != {False, True} for r in rows)):
        raise SystemExit("incomplete workload matrix")
    if report["larger"] or report["slower"]:
        raise SystemExit("per-case cost regression")
    if report["threshold"]["status"] == "failed":
        print("Fewer than two programs improved. Keep the experiment out of integration.")


if __name__ == "__main__":
    main()
