"""Compare word division with the tuned fixed_layout --all-passes profile.

Both builds must satisfy the original receipt oracles. Outside mul_div_floor
require identical executable bytes and identical CU for every transaction.
Report the affected kernel separately, including increases in CU or size.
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
LOWERING = {key: dict(skip_quotient_zeros=False, word_quotients=flag)
            for key, flag in (("base", False), ("test", True))}


def build(source, name):
    text = source.decode("utf-8")
    images, hashes = [], {}
    for key, options in LOWERING.items():
        blob = ir.encode_typed(text, **options)[0]
        if key == "base":
            require(blob == ir.encode(text), f"{name}: default lowering changed")
        image = compile_program(blob, **FLAGS)[0]
        repeat = ir.encode_typed(text, **options)[0]
        require(blob == repeat and image == compile_program(repeat, **FLAGS)[0],
                f"{name}: non-reproducible {key} build")
        images.append(image)
        hashes[key + "_ir_sha256"] = digest(blob)
    if b"mul_div_floor" not in source:
        require(images[0] == images[1], f"{name}: unrelated ELF changed")
    return images, hashes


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
            require(row["mul_div_floor"] or c["delta"] == 0,
                    f"{program.name} {c['label']}: unrelated transaction cost changed")
        if row["mul_div_floor"]:
            require(images[0] != images[1], f"{program.name}: inactive word division")
            print(program.name, "ELF bytes", row["base_bytes"], row["test_bytes"])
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
        require(all(digest(im) == pin for im in images), f"{name}: fixed-layout ELF changed")
        cases = oracle["gen"](name)
        base, test = [oracle["replay"](name, image, cases, key)
                      for key, image in zip(LOWERING, images, strict=True)]
        require(len(cases) == len(base) == count and base == test,
                f"{name}: missing or different signed receipts, including CU")
        for case, row in zip(cases, base, strict=True):
            require(case["id"] == row["id"] and row["match"], f"{name}: wrong result {row}")
        # Store identical receipts once, including each signed transaction digest.
        reports[name] = dict(source_sha256=digest(source), elf_sha256=pin, elf_bytes=len(images[0]),
                             inputs=cases, identical_receipts=base, **hashes)
        print(name, count, "identical signed receipts and CU,", len(images[0]), "ELF bytes")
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
                elf_sha256=digest(images[0]), rejected_by_oracle=len(images), **hashes)


def summary(rows):
    cases = [case for row in rows for case in row["cases"]]
    return dict(programs=len(rows), identical_elf=sum(r["base_sha256"] == r["test_sha256"] for r in rows),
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
    for name, values in totals.items():
        print(name, json.dumps(values, sort_keys=True), flush=True)
    report = dict(revision=sha, python=platform.python_version(), solders=version("solders"),
                  z3=version("z3-solver"), compile_program=FLAGS, encode_typed=LOWERING,
                  summary=totals, workloads=rows, negative_control=negative_control(), peers=peers(archive))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    require(totals["all"]["slower"] == 0, "a matrix transaction now costs more CU")


if __name__ == "__main__":
    main()
