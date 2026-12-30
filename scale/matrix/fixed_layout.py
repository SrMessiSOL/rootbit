"""Reproduce the fixed-layout comparison on the 49 local workload models."""
import argparse
import json
import platform
from importlib.metadata import version
from pathlib import Path

from rb import ir
from rb.compiler import compile_program
from scale.matrix.comparison import ROOT
from scale.matrix.run import inputs, measure_pair


def replay(*, all_passes=False, **options):
    if not __debug__:
        raise ValueError("the VM comparison needs assertions enabled")
    policy = dict(compact_math=True, register_alloc=True, typed_ranges=True,
                  word_proofs=True, **options)
    rows = []
    baseline = dict(policy)
    if all_passes:
        baseline.update(scalar_cleanup=False, relational_bounds=False)
    profiles = [dict(baseline, fixed_layout=False), dict(policy, fixed_layout=True)]
    for program in inputs(set(range(1, 50))):
        source = (ROOT / program.path).read_bytes()
        blob = ir.encode(source.decode("utf8"))
        images = [compile_program(blob, **config)[0] for config in profiles]
        for config, image in zip(profiles, images):
            if image != compile_program(blob, **config)[0]:
                raise ValueError(f"Non-reproducible image for {program.name}")
        rows.append(measure_pair(program, source, images, {}))
    if sorted(row["number"] for row in rows) != list(range(1, 50)):
        raise ValueError("incomplete fixed-layout comparison")
    costs = [c["test_cu"] - c["base_cu"] for r in rows for c in r["cases"]]
    if len(costs) != 278 or any({c["success"] for c in r["cases"]} != {False, True}
                              for r in rows):
        raise ValueError("missing outcomes in the fixed-layout matrix")
    return dict(profiles=profiles, python=platform.python_version(), solders=version("solders"),
                z3=version("z3-solver"), workloads=rows, cases=len(costs),
                cheaper=sum(d < 0 for d in costs), equal=sum(d == 0 for d in costs),
                slower=sum(d > 0 for d in costs),
                smaller=sum(r["test_bytes"] < r["base_bytes"] for r in rows),
                larger=sum(r["test_bytes"] > r["base_bytes"] for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--combined", action="store_true",
                        help="also enable both scalar passes and the peer comparison options on both sides")
    mode.add_argument("--all-passes", action="store_true",
                      help="compare the same peer policy with none and then all three passes")
    args = parser.parse_args()
    options = dict(private_spills=True, path_bounds=True, bounded_ratios=True,
                   compact_ratios=True, field_ranges=True, wide_ratio=True,
                   scalar_cleanup=True, relational_bounds=True) if args.combined or args.all_passes else {}
    report = replay(all_passes=args.all_passes, **options)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf8")
    print({k: v for k, v in report.items() if k != "workloads"})
    if report["larger"] or report["slower"]:
        raise SystemExit("fixed-layout regression")
