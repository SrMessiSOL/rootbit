"""Compare identical contract obligations with and without compact predicates."""
import argparse
import json
from pathlib import Path

from rb import ir
from rb.checks.promises import certify
from rb.compiler import compile_program
from scale.matrix import promises
from scale.matrix.portable import OPTIONS
from scale.matrix.predicates import IDS, totals
from scale.matrix.run import ROOT, digest, inputs, measure_pair, require, summarize


def declared(data):
    """Select by the checked declarations on disk. A missing report entry must fail."""
    rows = data["rows"]
    require(data["schema"] == 1 and [r["number"] for r in rows] == list(range(1, 51)),
            "need the complete promise inventory")
    folder = ROOT / "scale/promises"
    expected = {}
    for spec in sorted([*folder.glob("*.promise"), *folder.glob("*.property")]):
        keyword, name = spec.read_text(encoding="utf8").splitlines()[0].split()
        source = (folder / name).resolve()
        require(keyword == "source", "invalid source binding")
        if source.parent != folder:  # Companion examples have no scored signed fixtures.
            expected.setdefault(source.relative_to(ROOT).as_posix(), []).append(spec)
    selected = []
    for program, row in zip(inputs(set(IDS)), rows[:-1], strict=True):
        paths = expected.pop(program.path, [])
        require(program.number == row["number"] and program.name == row["name"], "workload mismatch")
        for suffix, key in ((".promise", "contracts"), (".property", "partial_properties")):
            names = [p.relative_to(ROOT).as_posix() for p in paths if p.suffix == suffix]
            require([d["path"] for d in row[key]] == names, "missing or unexpected declarations")
        if paths:
            selected.append((program, row, paths))
    require(selected and not expected and not rows[-1]["contracts"] and not rows[-1]["partial_properties"],
            "expected declared local workloads only")
    return selected


def replay(program, row, paths):
    require(__debug__, "signed checks require assertions")
    src = ROOT / program.path
    source = src.read_bytes()
    text = source.decode("utf8")
    require(row["implementation"] == [promises.file_info(src, program.path)], "different source")
    images = [compile_program(blob, **OPTIONS)[0]
              for blob in (ir.encode(text), ir.encode_typed(text, compact_predicates=True)[0])]
    require(digest(images[0]) == row["elf_sha256"], "different measured ELF")
    proofs = {d["path"]: d for d in row["contracts"] + row["partial_properties"]}
    for path in paths:
        name = path.relative_to(ROOT).as_posix()
        expected = proofs[name]
        claims = promises.OBLIGATIONS if path.suffix == ".promise" else promises.CONDITIONAL
        for compact, image in enumerate(images):
            built, proof = certify(path, compact=bool(compact))
            require(built == image and proof["elf_sha256"] == digest(image)
                    and proof["profile"] == dict(OPTIONS, compact_predicates=bool(compact))
                    and proof["source_sha256"] == digest(source)
                    and proof["promise_sha256"] == expected["sha256"] == digest(path.read_bytes())
                    and proof["status"] == "proved" and proof["scope"] == expected["scope"]
                    and proof["claims"] == expected["claims"] == dict.fromkeys(claims, "proved"),
                    f"proof drift for {name} with compact predicates {bool(compact)}")
    result = summarize(measure_pair(program, source, images, dict(both_profiles=list(proofs.values()))))
    require(all(result[k] == row[k] for k in ("fixture", "success", "rejected")), "signed fixture drift")
    return result


def report(raw):
    data = json.loads(raw)
    rows = [replay(*entry) for entry in declared(data)]
    total = totals(rows)
    total["identical"] = sum(r["base_sha256"] == r["test_sha256"] for r in rows)
    total["conditional_only"] = sum(not r["contracts"] and bool(r["partial_properties"]) for r in data["rows"])
    return dict(schema=1, revision=data["revision"], promises_sha256=digest(raw),
                options=OPTIONS, compact_predicates=[False, True], totals=total, rows=rows)


def markdown(result):
    t = result["totals"]
    lines = ["## Cost of compact predicates on workloads with proved declarations", "",
             f'{t["programs"]} workloads, including {t["conditional_only"]} with only a conditional effect. '
             "Every declaration was checked on both images. A conditional proof covers only its named fields "
             "on qualifying successes. The signed samples compare receipts and costs separately.",
             "", f'{t["smaller"]} smaller, {t["larger"]} larger and {t["identical"]} byte-identical ELFs. '
             f'{t["faster_ok"]} of {t["success"]} successes and {t["faster_fail"]} of {t["rejected"]} '
             f'rejections cost less. {t["slower"]} calls cost more. No per-workload selection.',
             "", "Values show the matrix candidate followed by the compact profile.", "",
             "| # | Workload | Obligations | ELF bytes | Success CU | Rejection CU | Higher CU cases |",
             "|---:|---|---|---:|---:|---:|---:|"]

    def add(r, prefix):
        lines.append(f'| {prefix} | {r["base_bytes"]} → {r["test_bytes"]} | '
                     f'{r["base_ok"]} → {r["test_ok"]} | {r["base_fail"]} → {r["test_fail"]} | {r["slower"]} |')

    increases = []
    for r in result["rows"]:
        kinds = sorted({"conditional" if "ConditionalEffect" in p["claims"] else "three-part"
                        for p in r["verification"]["both_profiles"]})
        add(r, f'{r["number"]} | {r["name"]} | {" + ".join(kinds)}')
        if r["test_bytes"] > r["base_bytes"]:
            increases.append(f'- {r["name"]} grew by {r["test_bytes"]-r["base_bytes"]} bytes.')
        for c in r["cases"]:
            delta = c["test_cu"] - c["base_cu"]
            if delta > 0:
                increases.append(f'- {r["name"]}, {c["label"]} used {delta} extra CU.')
    add(t, " | Total | ")
    return "\n".join([*lines, "", *increases]) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    result = report((out / "promises.json").read_bytes())
    (out / "promise-costs.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    (out / "promise-costs.md").write_text(markdown(result), encoding="utf8")


if __name__ == "__main__":
    main()
