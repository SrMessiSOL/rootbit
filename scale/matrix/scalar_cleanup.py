"""Opt-in scalar cleanup against the existing 49 independent local models."""
import argparse
import json
from pathlib import Path
from importlib.metadata import version

from rb import ir
from rb.compiler import compile_program
from scale.matrix.comparison import ROOT
from scale.matrix.run import inputs, measure_pair

POLICY = dict(compact_math=True, register_alloc=True, typed_ranges=True, word_proofs=True)


def replay():
    rows = []
    for program in inputs(set(range(1, 50))):
        source = (ROOT / program.path).read_bytes()
        blob = ir.encode(source.decode("utf8"))
        images = [compile_program(blob, **POLICY, scalar_cleanup=flag)[0] for flag in (False, True)]
        for im, flag in zip(images, (False, True)):
            if im != compile_program(blob, **POLICY, scalar_cleanup=flag)[0]:
                raise ValueError("non-reproducible linked image")
        row = measure_pair(program, source, images, {})
        deltas = [c["test_cu"]-c["base_cu"] for c in row["cases"]]
        row.update(cheaper=sum(d < 0 for d in deltas), equal=sum(d == 0 for d in deltas),
                   slower=sum(d > 0 for d in deltas), max_increase=max([0]+deltas))
        rows.append(row)
    if len(rows) != 49:
        raise ValueError("incomplete 49-workload local matrix")
    return dict(solders=version("solders"), profiles=POLICY, workloads=rows,
                cheaper=sum(r["cheaper"] for r in rows), equal=sum(r["equal"] for r in rows),
                slower=sum(r["slower"] for r in rows),
                smaller=sum(r["test_bytes"]<r["base_bytes"] for r in rows),
                larger=sum(r["test_bytes"]>r["base_bytes"] for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = replay()
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True)+"\n")
    print({k:v for k,v in report.items() if k != "workloads"})
    if report["larger"] or report["slower"]:
        raise SystemExit("scalar cleanup regression; keep profile experimental")


if __name__ == "__main__":
    main()
