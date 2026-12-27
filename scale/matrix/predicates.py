"""Compare compact_predicates off and on for the 49 local single-account workloads."""
import argparse
import json
from pathlib import Path

from rb import ir
from rb.compiler import compile_program
from scale.matrix.run import ROOT, digest, inputs, measure_pair, require, summarize


OPTIONS = dict(compact_math=True, register_alloc=True, typed_ranges=True)
IDS = range(1, 50)


def measure(program):
    require(__debug__, "enable assertions for signed account checks")
    source = (ROOT / program.path).read_bytes()
    blobs = [ir.encode_typed(source.decode("utf8"), compact_predicates=enabled)[0]
             for enabled in (False, True)]
    images = [compile_program(blob, **OPTIONS)[0] for blob in blobs]
    return measure_pair(program, source, images, dict(base_ir_sha256=digest(blobs[0]),
                                                      test_ir_sha256=digest(blobs[1])))


def totals(rows):
    keys = ("base_bytes", "test_bytes", "success", "rejected", "base_ok", "test_ok",
            "base_fail", "test_fail", "slower")
    result = {key: sum(r[key] for r in rows) for key in keys}
    result.update(programs=len(rows), max_increase=max(r["max_increase"] for r in rows),
                  smaller=sum(r["test_bytes"] < r["base_bytes"] for r in rows),
                  larger=sum(r["test_bytes"] > r["base_bytes"] for r in rows))
    for success, group in ((True, "ok"), (False, "fail")):
        deltas = [c["test_cu"] - c["base_cu"] for r in rows for c in r["cases"]
                  if c["success"] == success]
        result["faster_" + group] = sum(d < 0 for d in deltas)
        result["slower_" + group] = sum(d > 0 for d in deltas)
    return result


def markdown(report):
    total = report["totals"]
    lines = ["### Compact predicates on local single-account workloads", "",
             "Each pair changes only `compact_predicates` from off to on with typed ranges, "
             "compact arithmetic and register allocation enabled. The totals count each signed "
             "case once per profile. This experiment excludes linked programs and Percolator.", "",
             f'{total["smaller"]} smaller images and {total["larger"]} larger images. '
             f'{total["faster_ok"]} successes and {total["faster_fail"]} rejections cost fewer CU. '
             f'{total["slower_ok"]} successes and {total["slower_fail"]} rejections cost more.', "",
             "| Workload | ELF bytes | Successes | Success CU | Rejections | Rejection CU | "
             "Slower cases | Worst CU increase |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]

    def add(label, r):
        lines.append(f'| {label} | {r["base_bytes"]} → {r["test_bytes"]} | {r["success"]} | '
                     f'{r["base_ok"]} → {r["test_ok"]} | {r["rejected"]} | '
                     f'{r["base_fail"]} → {r["test_fail"]} | {r["slower"]} | {r["max_increase"]} |')

    add("All 49", total)
    for label, cohort in report["cohorts"].items():
        add(label, cohort)
    for row in report["rows"]:
        add(f'{row["number"]} {row["name"]}', row)
    return "\n".join(lines) + "\n"


def save(out, rows):
    require([r["number"] for r in rows] == list(IDS)
            and len({r["path"] for r in rows}) == len(IDS)
            and len({r["source_sha256"] for r in rows}) == len(IDS),
            "need all 49 distinct local workloads in order")
    rows = [summarize(r) for r in rows]
    cohorts = {f"{lo}-{hi}": totals(rows[lo-1:hi]) for lo, hi in ((1, 20), (21, 40), (41, 49))}
    total = totals(rows)
    report = dict(options=OPTIONS, compact_predicates=[False, True], totals=total,
                  cohorts=cohorts, rows=rows)
    out.mkdir(exist_ok=True, parents=True)
    (out / "predicates.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    (out / "predicates.md").write_text(markdown(report), encoding="utf8")
    if total["larger"] or total["slower"]:
        raise SystemExit(f'{total["larger"]} larger images and {total["slower"]} slower cases. '
                         'See predicates.json for individual comparisons.')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    save(args.out, [measure(p) for p in inputs(set(IDS))])
