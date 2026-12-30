"""Compare frame registers with #111's tuned compact word profile.

Hold typed IR fixed. Both builds must satisfy the original receipt oracles.
Reject larger ELF images and any CU increase on individual transactions.
"""
import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
from runpy import run_path
import subprocess

from rb import ir
from rb.compiler import compile_program
from scale.matrix.comparison import ROOT
from scale.matrix.run import digest, inputs, measure_pair, require
from tools.profile_elf import profile


PEERS = ROOT / "scale" / "relational-experiment"
# Fixed-layout proof builds from scale/FIXED_LAYOUT.md.
PINS = {
    "refund": (1248, "3e3990580a74840268a2db4a238122b544546c26e0be8db2125c3527cb317b16"),
    "move": (1684, "999b8df360f8c24084cad82869681571e42e9c032dfc6c1c2b4baf6bcf4eea31"),
}
FLAGS = dict(compact_math=True, register_alloc=True, typed_ranges=True, word_proofs=True,
             private_spills=True, path_bounds=True, bounded_ratios=True, compact_ratios=True,
             field_ranges=True, wide_ratio=True, scalar_cleanup=True, relational_bounds=True,
             fixed_layout=True)
LOWERING = dict(skip_quotient_zeros=False, word_quotients=True)
BUILDS = {"base": dict(FLAGS, compact_words=True),
          "test": dict(FLAGS, compact_words=True, frame_registers=True)}


def build(source, name):
    text = source.decode("utf-8")
    blob = ir.encode_typed(text, **LOWERING)[0]
    repeat = ir.encode_typed(text, **LOWERING)[0]
    require(blob == repeat, f"{name}: non-reproducible IR")
    if b"mul_div_floor" not in source:
        require(blob == ir.encode(text), f"{name}: unrelated lowering changed")
    images = []
    for key, options in BUILDS.items():
        image = compile_program(blob, **options)[0]
        require(image == compile_program(repeat, **options)[0],
                f"{name}: non-reproducible {key} build")
        images.append(image)
    require(len(images[1]) <= len(images[0]), f"{name}: ELF grew")
    return images, dict(ir_sha256=digest(blob))


def matrix(archive):
    rows = []
    for program, ref in zip(inputs(set(range(1, 50))), archive["combined"]["matrix"], strict=True):
        source = (ROOT / program.path).read_bytes()
        require(program.number == ref["number"] and digest(source) == ref["source_sha256"],
                f"{program.name}: matrix fixture changed")
        images, hashes = build(source, program.name)
        row = measure_pair(program, source, images, hashes)
        cases = row["cases"]
        require({c["success"] for c in cases} == {True, False} and all(c["fee"] == 10000 for c in cases),
                f"{program.name}: missing outcome or incorrect two-signature fee")
        row["mul_div_floor"] = b"mul_div_floor" in source
        for c in cases:
            c["delta"] = c["test_cu"] - c["base_cu"]
            require(c["delta"] <= 0, f"{program.name} {c['label']}: transaction cost increased")
        if images[0] != images[1]:
            print(program.name, "ELF bytes", row["base_bytes"], row["test_bytes"])
            for key in ("base", "test"):
                static = row[key + "_profile"]
                print(key, "static r10 loads/stores", static["stack_loads"], static["stack_stores"])
            for c in cases:
                print(c["label"], c["base_cu"], c["test_cu"], "CU")
        rows.append(row)
    require([r["number"] for r in rows] == list(range(1, 50))
            and [r["number"] for r in rows if r["mul_div_floor"]] == [45]
            and sum(len(r["cases"]) for r in rows) == 278, "incomplete local program matrix")
    return rows


def peers(archive):
    # The existing oracle validates instruction error and index, account effects,
    # rollback, fees, absence of CPI and return data on each signed message.
    oracle = run_path(str(PEERS / "replay.py"))
    reports = {}
    for name, (count, pin) in PINS.items():
        path = PEERS / "sources" / (name + ".root")
        source = path.read_bytes()
        require(digest(source) == archive["source"][path.name], f"{name}: source changed")
        images, hashes = build(source, name)
        require(digest(images[0]) == pin, f"{name}: fixed-layout control ELF changed")
        cases = oracle["gen"](name)
        base, test = [oracle["replay"](name, image, cases, key)
                      for key, image in zip(BUILDS, images, strict=True)]
        require(len(cases) == count, f"{name}: incomplete inputs")
        for case, a, b in zip(cases, base, test, strict=True):
            old, new = a.pop("cu"), b.pop("cu")
            require(a == b and case["id"] == a["id"] and a["match"], f"{name}: wrong result {a}")
            require(new <= old, f"{name} {a['id']}: transaction cost increased")
            a.update(base_cu=old, test_cu=new, delta=new-old)
        cheaper = sum(r["delta"] < 0 for r in base)
        reports[name] = dict(source_sha256=digest(source), base_sha256=pin, test_sha256=digest(images[1]),
                             base_bytes=len(images[0]), test_bytes=len(images[1]), cheaper=cheaper,
                             base_profile=profile(images[0]), test_profile=profile(images[1]),
                             inputs=cases, receipts=base, **hashes)
        print(name, count, "matching signed receipts,", cheaper, "cheaper, ELF bytes", *map(len, images))
    return reports


def negative_control():
    # Reuse the known wrong sensor write against the same independent VM oracle.
    from tests.test_fixed_layout import LayoutVM, METER, vectors
    check = LayoutVM()
    case = next(vectors(False))
    wrong = METER.replace("sensor.value = score", "sensor.value = 0")
    images, hashes = build(wrong.encode(), "wrong sensor write")
    for image in images:
        with check.assertRaisesRegex(AssertionError, case[0]):
            check.run_case(image, case)
    return dict(case=case[0], wrong_source_sha256=digest(wrong.encode()),
                base_sha256=digest(images[0]), test_sha256=digest(images[1]),
                rejected_by_oracle=len(images), **hashes)


def summary(rows):
    cases = [case for row in rows for case in row["cases"]]
    return dict(programs=len(rows), identical_elf=sum(r["base_sha256"] == r["test_sha256"] for r in rows),
                base_bytes=sum(r["base_bytes"] for r in rows), test_bytes=sum(r["test_bytes"] for r in rows),
                base_cu=sum(c["base_cu"] for c in cases), test_cu=sum(c["test_cu"] for c in cases),
                cases=len(cases), accepted=sum(c["success"] for c in cases),
                rejected=sum(not c["success"] for c in cases),
                cheaper=sum(c["delta"] < 0 for c in cases), equal=sum(c["delta"] == 0 for c in cases),
                slower=sum(c["delta"] > 0 for c in cases))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(__debug__, "the VM oracles require assertions")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    require(sha == os.getenv("HARNESS", sha), "unexpected compiler revision")
    archive = json.loads((PEERS / "expected.json").read_text(encoding="utf-8"))
    require(dict(archive["combined"]["options"], relational_bounds=True, fixed_layout=True) == FLAGS,
            "unexpected fixed-layout compiler profile")
    rows = matrix(archive)
    groups = {"simple": rows[:20], "medium": rows[20:40], "advanced": rows[40:],
              "unrelated": [r for r in rows if not r["mul_div_floor"]], "all": rows}
    totals = {name: summary(group) for name, group in groups.items()}
    require((totals["all"]["base_bytes"], totals["all"]["base_cu"]) == (149344, 87075),
            "standalone control changed since #111 run 52813938861")
    for name, values in totals.items():
        print(name, json.dumps(values, sort_keys=True), flush=True)
    report = dict(revision=sha, python=platform.python_version(), solders=version("solders"),
                  z3=version("z3-solver"), compile_program=BUILDS, encode_typed=LOWERING,
                  summary=totals, workloads=rows, negative_control=negative_control(), peers=peers(archive))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    require(totals["all"]["slower"] == 0, "a matrix transaction now costs more CU")


if __name__ == "__main__":
    main()
