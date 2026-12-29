"""Compare compact_predicates off and on for the 49 local single-account workloads."""
import argparse
from itertools import combinations
import json
from pathlib import Path

from rb import ir
from rb.compiler import compile_program
from scale.matrix.run import ROOT, digest, inputs, measure_pair, require, summarize


OPTIONS = dict(compact_math=True, register_alloc=True, typed_ranges=True)
IDS = range(1, 50)
FLAGS = ("compact_predicates", "signed_word", "reuse_literals")
PROFILES = {"+".join(enabled) or "control": {key: key in enabled for key in FLAGS}
            for n in range(len(FLAGS) + 1) for enabled in combinations(FLAGS, n)}


def measure(program):
    require(__debug__, "enable assertions for signed account checks")
    source = (ROOT / program.path).read_bytes()
    blobs = [ir.encode_typed(source.decode("utf8"), compact_predicates=enabled)[0]
             for enabled in (False, True)]
    images = [compile_program(blob, **OPTIONS)[0] for blob in blobs]
    return measure_pair(program, source, images, dict(base_ir_sha256=digest(blobs[0]),
                                                      test_ir_sha256=digest(blobs[1])))


SPILL_CONTROL = dict(OPTIONS, compact_predicates=True, signed_word=True, reuse_literals=True)
FIELD_CONTROL = dict(SPILL_CONTROL, private_spills=True)


def measure_spills(program):
    """Hold the full scalar lowering and IR fixed. Change only frame allocation."""
    return scalar_pair(program, "private_spills")


def measure_field_ranges(program):
    """Compare both field policies on one IR with private spills enabled."""
    return scalar_pair(program, "field_ranges", private_spills=True)


def scalar_pair(program, flag, **fixed):
    require(__debug__, "enable assertions for signed account checks")
    source = (ROOT / program.path).read_bytes()
    blob = ir.encode_typed(source.decode("utf8"), compact_predicates=True, signed_word=True)[0]
    images = [compile_program(blob, reuse_literals=True, **OPTIONS, **fixed, **{flag: enabled})[0]
              for enabled in (False, True)]
    return measure_pair(program, source, images, dict(base_ir_sha256=digest(blob),
                                                      test_ir_sha256=digest(blob)))


def measure_profiles(program):
    """Reuse receipts only for byte-identical ELFs in this one fixture."""
    require(__debug__, "enable assertions for signed account checks")
    source = (ROOT / program.path).read_bytes()
    blobs, images, pairs, results = {}, {}, {}, {}
    for name, flags in PROFILES.items():
        lowering = flags["compact_predicates"], flags["signed_word"]
        if lowering not in blobs:
            blobs[lowering] = ir.encode_typed(source.decode("utf8"), compact_predicates=lowering[0],
                                              signed_word=lowering[1])[0]
        blob = blobs[lowering]
        key = blob, flags["reuse_literals"]
        if key not in images:
            images[key] = compile_program(blob, reuse_literals=key[1], **OPTIONS)[0]
        image = images[key]
        if name == "control":
            base, base_ir = image, digest(blob)
            continue
        if image not in pairs:
            pairs[image] = measure_pair(program, source, [base, image], {})
        pair = pairs[image]
        if "control" not in results:
            # The first comparison already ran the unmodified control.
            results["control"] = pairs[base] = dict(
                pair, test_bytes=pair["base_bytes"], test_sha256=pair["base_sha256"],
                test_profile=pair["base_profile"],
                cases=[dict(c, test_cu=c["base_cu"]) for c in pair["cases"]],
                verification=dict(base_ir_sha256=base_ir, test_ir_sha256=base_ir))
        results[name] = dict(pair, verification=dict(base_ir_sha256=base_ir, test_ir_sha256=digest(blob)))
    return results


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
    flag, = (k for k in ("field_ranges", "private_spills", "compact_predicates") if k in report)
    name = flag.replace("_", " ").capitalize()
    options = ", ".join(f"`{k}`" for k in report["options"])
    lines = [f"### {name} on local single-account workloads", "",
             f"Each pair changes only `{flag}` from off to on with {options} enabled. "
             "The totals count each signed "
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


def check_inventory(rows):
    require([r["number"] for r in rows] == list(IDS)
            and len({r["path"] for r in rows}) == len(IDS)
            and len({r["source_sha256"] for r in rows}) == len(IDS),
            "need all 49 distinct local workloads in order")


def save(out, rows, *, spills=False, field_ranges=False):
    check_inventory(rows)
    require(not (spills and field_ranges), "change only one compiler option per comparison")
    if field_ranges:
        require(all(v.get("base_ir_sha256") and v["base_ir_sha256"] == v.get("test_ir_sha256")
                    for v in (r["verification"] for r in rows)), "field ranges require identical IR")
    rows = [summarize(r) for r in rows]
    cohorts = {f"{lo}-{hi}": totals(rows[lo-1:hi]) for lo, hi in ((1, 20), (21, 40), (41, 49))}
    total = totals(rows)
    if field_ranges:
        stem, options, flag = "field-ranges", FIELD_CONTROL, "field_ranges"
    elif spills:
        stem, options, flag = "private-spills", SPILL_CONTROL, "private_spills"
    else:
        stem, options, flag = "predicates", OPTIONS, "compact_predicates"
    report = dict(options=options, totals=total, cohorts=cohorts, rows=rows)
    report[flag] = [False, True]
    out.mkdir(exist_ok=True, parents=True)
    (out / f"{stem}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    (out / f"{stem}.md").write_text(markdown(report), encoding="utf8")
    if total["larger"] or total["slower"]:
        raise SystemExit(f'{total["larger"]} larger images and {total["slower"]} slower cases. '
                         f'See {stem}.json for individual comparisons.')


def save_profiles(out, samples):
    profiles = {}
    lines = ["### Scalar profiles on 49 single-account programs", "",
             "All builds enable typed ranges, compact math and register allocation. Each row compares "
             "against the same control. Reuse applies only to identical images within one workload. "
             "Both compact predicates alone and the full combination must avoid size and CU "
             "regressions. See scalars.json for per-case costs.", "",
             "| Enabled options | ELF bytes | Smaller | Larger | Success CU | Rejection CU | "
             "Faster | Slower successes | Slower rejections | Worst CU increase |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, flags in PROFILES.items():
        rows = [summarize(sample[name]) for sample in samples]
        check_inventory(rows)
        identity = [(r["fixture"], r["base_sha256"], [c["base_cu"] for c in r["cases"]]) for r in rows]
        if name == "control":
            control = identity
        require(identity == control, f"changed control or fixture for {name}")
        t = totals(rows)
        profiles[name] = dict(flags=flags, totals=t, rows=rows)
        lines.append(f'| {name} | {t["test_bytes"]} | {t["smaller"]} | {t["larger"]} | '
                     f'{t["test_ok"]} | {t["test_fail"]} | {t["faster_ok"] + t["faster_fail"]} | '
                     f'{t["slower_ok"]} | {t["slower_fail"]} | {t["max_increase"]} |')
    out.mkdir(exist_ok=True, parents=True)
    data = dict(options=OPTIONS, profiles=profiles)
    (out / "scalars.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
    (out / "scalars.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    save(out, profiles["compact_predicates"]["rows"])
    combined = profiles["+".join(FLAGS)]["totals"]
    if combined["larger"] or combined["slower"]:
        raise SystemExit("Combined scalar regression. See scalars.json for individual comparisons.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--profiles", action="store_true", help="also compare scalar profiles, private spills and field ranges")
    args = parser.parse_args()
    if args.profiles:
        save_profiles(args.out, [measure_profiles(p) for p in inputs(set(IDS))])
        save(args.out, [measure_spills(p) for p in inputs(set(IDS))], spills=True)
        save(args.out, [measure_field_ranges(p) for p in inputs(set(IDS))], field_ranges=True)
    else:
        save(args.out, [measure(p) for p in inputs(set(IDS))])
