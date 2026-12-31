"""Compare #112's frame-register profile with integrated result-word promotion.

The same checked source and typed IR must preserve every tested receipt. Reject
any larger ELF or costlier transaction, even when aggregate cost improves.
Both builds use this checkout's account reload and bounded layout rules. Only
result_words changes. Pin the control to the #112 matrix totals and peer ELFs
from Actions run 52816423189. These are finite signed LiteSVM examples.

Run in Actions with PYTHONPATH="$PWD:$PWD/tests" python -B -m scale.matrix.unified
--out unified.json --reference word_small.json. The reference is the control
replay from the same revision or the original #112. Keep the 49 standalone
models, two direct-ABI peers, two native loops and wrong-write control separate.
For native loops compare the full trial with layout and result promotion off
against the full trial with both enabled. Result promotion itself skips loops.
No published defaults or source syntax change.
"""
import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
from runpy import run_path
import subprocess

from rb import build_profile, ir
from rb.compiler import compile_program
from scale.matrix import word_small
from scale.matrix.run import ROOT, digest, inputs, measure_pair, require, summarize


BASE = dict(word_small.BUILDS["test"], result_words=False)
TRIAL = dict(BASE, result_words=True)
LOOP_BASE = dict(BASE, fixed_layout=False)
ORIGINAL = "9c34df844a4ef09c9f4a7d93516bc34bce32f8ea"


def build(source, name, *, loop=False, profiles=None):
    lowering = dict(word_small.LOWERING, native_loops=loop)
    blob = ir.encode_typed(source.decode(), **lowering)[0]
    repeat = ir.encode_typed(source.decode(), **lowering)[0]
    require(blob == repeat, f"{name}: non-reproducible IR")
    images, hashes = [], dict(ir_sha256=digest(blob))
    for opts in profiles or (LOOP_BASE if loop else BASE, TRIAL):
        opts = dict(opts)
        current, rebuilt = blob, repeat
        if opts.pop("fused_borrow", False):
            # This option acts during checked integer lowering, before codegen.
            require(len(images) == 1, "use the original IR for the control")
            current = ir.encode_typed(source.decode(), **lowering, fused_borrow=True)[0]
            rebuilt = ir.encode_typed(source.decode(), **lowering, fused_borrow=True)[0]
            require(current == rebuilt, f"{name}: non-reproducible candidate IR")
            hashes["candidate_ir_sha256"] = digest(current)
        if opts == build_profile.CHECKED and not loop:
            # Machine code from the same front end as CLI/MCP. The other
            # build stays on the explicit historical lowering and options.
            shared, compiler = build_profile.prepare(source.decode(), {})
            require(shared == current, f"{name}: shared IR differs from benchmark")
            raw = compiler.build()[0]
        else:
            raw = compile_program(current, **opts)[0]
        require(raw == compile_program(rebuilt, **opts)[0], f"{name}: non-reproducible ELF")
        images.append(raw)
    return images, hashes


def metrics(rows):
    totals = word_small.summary(rows)
    totals.update(smaller=sum(r["test_bytes"] < r["base_bytes"] for r in rows),
                  larger=sum(r["test_bytes"] > r["base_bytes"] for r in rows))
    for key in ("base_ok", "test_ok", "base_fail", "test_fail"):
        totals[key] = sum(r[key] for r in rows)
    return totals


def record(row):
    summarize(row)
    for case in row["cases"]:
        case["delta"] = case["test_cu"] - case["base_cu"]
        if case["delta"] > 0:
            print(row["name"], case["label"], "CU increase", case["delta"])
    print(row["name"], json.dumps(metrics([row]), sort_keys=True), flush=True)
    return row


def matrix(archive, profiles=None):
    rows = []
    for program, ref in zip(inputs(set(range(1, 50))), archive["combined"]["matrix"], strict=True):
        source = (ROOT / program.path).read_bytes()
        require(program.number == ref["number"] and digest(source) == ref["source_sha256"],
                f"{program.name}: matrix source changed")
        images, hashes = build(source, program.name, profiles=profiles)
        row = measure_pair(program, source, images, hashes)
        require(all(c["fee"] == 10000 for c in row["cases"]), f"{program.name}: wrong fee")
        rows.append(record(row))
    require([r["number"] for r in rows] == list(range(1, 50)), "incomplete standalone matrix")
    return rows


def peers(archive, profiles=None, pins=None):
    oracle = run_path(str(word_small.PEERS / "replay.py"))
    reports = {}
    for name, (count, pin) in word_small.PINS.items():
        path = word_small.PEERS / "sources" / (name + ".root")
        source = path.read_bytes()
        require(digest(source) == archive["source"][path.name], f"{name}: peer source changed")
        (base, test), hashes = build(source, name, profiles=profiles)
        if pins is not None:
            pin = pins[name]
        require(digest(base) == pin, f"{name}: peer control ELF changed")
        vectors = oracle["gen"](name)
        require(len(vectors) == count, f"{name}: incomplete inputs")
        before = oracle["replay"](name, base, vectors, "base")
        after = oracle["replay"](name, test, vectors, "test")
        for case, a, b in zip(vectors, before, after, strict=True):
            old, new = a.pop("cu"), b.pop("cu")
            require(a == b and a["match"] and a["id"] == case["id"],
                    f"{name}: receipt mismatch at {case['id']}")
            a.update(label=str(a["id"]), success=not a["failed"], base_cu=old, test_cu=new)
        reports[name] = record(dict(number=name, name=name, path=str(path.relative_to(ROOT)),
                                    source="direct ABI", source_sha256=digest(source),
                                    base_sha256=pin, test_sha256=digest(test),
                                    base_bytes=len(base), test_bytes=len(test),
                                    verification=hashes, inputs=vectors, cases=before))
    return reports


def loops(profiles=None):
    from tests import test_fixed_layout_loops as examples
    vm = examples.fixed.LayoutVM()
    reports = {}
    for name, text, vectors, count in (
        ("samples", examples.SAMPLE, examples.samples, 7),
        ("installments", examples.PAY, examples.installments, 8),
    ):
        (base, trial), hashes = build(text.encode(), name, loop=True, profiles=profiles)
        cases = []
        for case in vectors():
            tx, old = vm.run_case(base, case)
            same, new = vm.run_case(trial, case)
            require(tx == same, f"{name} {case[0]}: different signed messages")
            cases.append(dict(label=case[0], success=case[-1] is None, error=case[-1],
                              tx_sha256=digest(tx), base_cu=old, test_cu=new))
        require(len(cases) == count, f"{name}: incomplete loop cases")
        reports[name] = record(dict(number=name, name=name, path="tests/test_fixed_layout_loops.py",
                                    source="native loop", source_sha256=digest(text.encode()),
                                    base_sha256=digest(base), test_sha256=digest(trial),
                                    base_bytes=len(base), test_bytes=len(trial),
                                    verification=hashes, cases=cases))
    return reports


def compare_reference(path, sha, rows, direct):
    data = path.read_bytes()
    ref = json.loads(data)
    require(ref["revision"] in (ORIGINAL, sha) and ref["compile_program"] == word_small.BUILDS
            and ref["encode_typed"] == word_small.LOWERING, "wrong reference revision or profile")
    for row in [*rows, *direct.values()]:
        idx = row["number"]
        peer = isinstance(idx, str)
        prior = ref["peers"][idx] if peer else ref["workloads"][idx - 1]
        require(row["source_sha256"] == prior["source_sha256"]
                and row["base_sha256"] == prior["test_sha256"]
                and row["verification"]["ir_sha256"] == (prior if peer else prior["verification"])["ir_sha256"],
                f"{idx}: reference input or ELF changed")
        for a, b in zip(row["cases"], prior["receipts" if peer else "cases"], strict=True):
            require(a["tx_sha256"] == b["tx_sha256"] and a["base_cu"] == b["test_cu"]
                    and a["fee"] == b["fee"] and a["success"] == (not b["failed"] if peer else b["success"]),
                    f"{idx}: reference transaction or CU changed at {a['label']}")
    return dict(revision=ref["revision"], report_sha256=digest(data))


def negative_control(profiles=None):
    from tests.test_fixed_layout import LayoutVM, METER, vectors
    vm = LayoutVM()
    case = next(vectors(False))
    wrong = METER.replace("sensor.value = score", "sensor.value = 0").encode()
    images, hashes = build(wrong, "wrong sensor write", profiles=profiles)
    for image in images:
        with vm.assertRaisesRegex(AssertionError, case[0]):
            vm.run_case(image, case)
    return dict(case=case[0], wrong_source_sha256=digest(wrong), rejected_by_oracle=len(images),
                base_sha256=digest(images[0]), test_sha256=digest(images[1]), **hashes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reference", type=Path, help="compare each control ELF and CU to word_small.json")
    args = parser.parse_args()
    require(__debug__, "the VM oracles require assertions")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    require(sha == os.getenv("HARNESS", sha), "unexpected compiler revision")
    archive = json.loads((word_small.PEERS / "expected.json").read_text(encoding="utf-8"))
    rows = matrix(archive)
    groups = dict(simple=rows[:20], medium=rows[20:40], advanced=rows[40:], all=rows)
    totals = {name: metrics(group) for name, group in groups.items()}
    for name, values in totals.items():
        print(name, json.dumps(values, sort_keys=True), flush=True)
    control = totals["all"]
    require((control["cases"], control["accepted"], control["base_bytes"], control["base_cu"])
            == (278, 151, 144560, 84341), "control changed since #112 run 52816423189")
    direct = peers(archive)
    history = compare_reference(args.reference, sha, rows, direct) if args.reference else None
    native = loops()
    report = dict(revision=sha, python=platform.python_version(), solders=version("solders"),
                  z3=version("z3-solver"), compile_program=dict(base=BASE, test=TRIAL),
                  encode_typed=word_small.LOWERING, summary=totals, workloads=rows,
                  reference=history, peers=direct, negative_control=negative_control(),
                  loops=native, loop_control=LOOP_BASE, loop_lowering=dict(word_small.LOWERING, native_loops=True))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    regressions = [r["name"] for r in [*rows, *direct.values(), *native.values()] if r["decision"] == "retain"]
    require(not regressions, f"ELF size or transaction CU increased in {regressions}")


if __name__ == "__main__":
    main()
