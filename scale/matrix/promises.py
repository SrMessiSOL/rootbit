"""Attach separately checked promises to the same ELFs as the 50-workload replay."""
import argparse
import ast
from hashlib import sha256
import json
from pathlib import Path

from scale.matrix import lean
from scale.matrix.report import coverage


ROOT = Path(__file__).resolve().parents[2]
OBLIGATIONS = ("OnlyIf", "Works", "Effect")
CONDITIONAL = ("ConditionalEffect",)


def require(value, message):
    if not value:
        raise ValueError(message)


def file_info(path, name):
    data = path.read_bytes()
    return dict(path=name, lines=len(data.decode("utf8").splitlines()), sha256=sha256(data).hexdigest())


def core_sources(port):
    """Read the pinned link manifest as data. Several selectors share one file."""
    if port is None:
        return []
    port = port.resolve()
    lean.check_port(port)
    base = port / "lean_core"
    tree = ast.parse((base / "check.py").read_bytes())
    fn, = (f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == "compile_core")
    paths, = (ast.literal_eval(s.value) for s in fn.body if isinstance(s, ast.Assign)
              and len(s.targets) == 1 and getattr(s.targets[0], "id", None) == "files")
    names = sorted({name for _, name in paths})
    require(names and all(Path(n).name == n and n.endswith(".root") for n in names),
            "expected local Core sources")
    return [file_info(base / n, f"percolator-rootbit@{lean.PORT}/lean_core/{n}") for n in names]


def inventory(matrix, scan, port):
    from scale.matrix import run
    require(__debug__, "enable assertions for signed account checks")
    rows = matrix["rows"]
    require(matrix["schema"] == 1 and matrix["errors"] == {}
            and [r["number"] for r in rows] == list(range(1, 51)), "expected 50 ordered matrix rows")
    core = lean.matrix_row(scan, matrix["revision"])
    programs = list(run.inputs(set(range(1, 50))))
    require(len(programs) == 49, "missing local workloads")
    result = []
    for actual, program in zip(rows, [*programs, None], strict=True):
        expected = run.summarize(core if program is None else run.measure(program))
        expected.update(coverage(expected))
        # Previous-run deltas may vary with the selected baseline. Recheck
        # the image, full receipts, source and measured totals for this run.
        observed = {k: actual[k] for k in expected}
        require(json.dumps(expected, sort_keys=True) == json.dumps(observed, sort_keys=True),
                f'matrix evidence mismatch at row {expected["number"]}')
        files = (core_sources(port) if program is None else
                 [file_info(ROOT / program.path, program.path)])
        row = {key: expected[key] for key in ("number", "name", "scope", "evidence", "limits",
                                              "success", "rejected", "fixture")}
        row.update(elf_sha256=expected["test_sha256"], implementation=files, contracts=[])
        if program is None:
            row.update(differences=expected["differences"], selectors=expected["selectors"],
                       lean_core=lean.CORE, reference_sha256=lean.LEAN_SHA)
        result.append(row)
    return result


def attach(rows, directory, certify):
    """Identify programs by path, source digest and measured bytes, never by name."""
    directory = directory.resolve()
    index = {f["path"]: row for row in rows for f in row["implementation"]}
    companions = {}
    paths = sorted(directory.glob("*.promise"))
    require(paths, "no promise declarations")
    for path in paths + sorted(directory.glob("*.property")):
        partial = path.suffix == ".property"
        obligations = CONDITIONAL if partial else OBLIGATIONS
        keyword, rel = path.read_text(encoding="utf8").splitlines()[0].split()
        source = (directory / rel).resolve()
        require(keyword == "source" and source.suffix == ".root", "invalid promise source")
        name = source.relative_to(ROOT).as_posix()
        row = index.get(name)
        try:
            image, proof = certify(path)
        except ValueError as exc:
            raise ValueError(f"{path.name}: {exc}") from exc
        declaration = file_info(path, path.relative_to(ROOT).as_posix())
        digest = sha256(image).hexdigest()
        if row is None:
            require(not partial and source.parent == directory, "expected a known matrix source")
            row = companions.setdefault(name, dict(name=name, implementation=[file_info(source, name)],
                                                     elf_sha256=digest, contracts=[]))
        implementation, = row["implementation"]
        require(proof["status"] == "proved" and proof["claims"] == dict.fromkeys(obligations, "proved")
                and isinstance(proof["scope"], str) and proof["scope"].strip()
                and proof["promise_sha256"] == declaration["sha256"]
                and proof["source_sha256"] == implementation["sha256"] == sha256(source.read_bytes()).hexdigest()
                and proof["elf_sha256"] == digest == row["elf_sha256"], f"unbound promise {path.name}")
        key = "partial_properties" if partial else "contracts"
        row.setdefault(key, []).append(dict(**declaration, scope=proof["scope"], claims=proof["claims"]))
    return list(companions.values())


def summarize(rows):
    def count(files):
        unique = {file["path"]: file["lines"] for file in files}
        return sum(unique.values())

    for row in rows:
        contracts = row["contracts"]
        row["claims"] = dict.fromkeys(OBLIGATIONS, "undeclared")
        for contract in contracts:
            require(contract["claims"] == dict.fromkeys(OBLIGATIONS, "proved"), "incomplete proof")
            row["claims"] = contract["claims"]
        partial = row.setdefault("partial_properties", [])
        for prop in partial:
            require(prop["claims"] == dict.fromkeys(CONDITIONAL, "proved"), "invalid conditional proof")
        row["implementation_lines"] = count(row["implementation"]) if row["implementation"] else None
        row["promise_lines"] = count(contracts)
        row["property_lines"] = count(partial)
    return dict(workloads=len(rows), declared=sum(bool(r["contracts"]) for r in rows),
                conditional_rows=sum(bool(r["partial_properties"]) for r in rows),
                conditional_only=sum(bool(r["partial_properties"]) and not r["contracts"] for r in rows),
                property_lines=count(f for r in rows for f in r["partial_properties"]),
                implementation_lines=count(f for r in rows for f in r["implementation"]),
                missing_sources=[r["name"] for r in rows if not r["implementation"]],
                promise_lines=count(f for r in rows for f in r["contracts"]))


def report(matrix, scan, port=None):
    from rb.checks.promises import certify
    rows = inventory(matrix, scan, port)
    companions = attach(rows, ROOT / "scale/promises", certify)
    return dict(schema=1, revision=matrix["revision"], rows=rows, companions=companions,
                totals=summarize(rows), companion_totals=summarize(companions))


def markdown(data):
    rows, totals = data["rows"], data["totals"]
    partial = " (partial)" if totals["missing_sources"] else ""
    lines = ["## Explicit promises and sampled behavior", "",
             f'Matrix revision `{data["revision"]}`. **{totals["declared"]} of {len(rows)} workloads** have '
             'all three promises proved for the measured candidate under the scopes below. '
             f'{totals["conditional_rows"]} rows have conditional properties, '
             f'including {totals["conditional_only"]} without a full three-part declaration. '
             'Reviewers decide if the promises are adequate. The receipt counts are samples.',
             "", f'Physical lines including blanks and comments, counting shared files once{partial}. '
             f'Implementation {totals["implementation_lines"]}, promises {totals["promise_lines"]}, '
             f'conditional properties {totals["property_lines"]}. '
             'Tooling, ABI assumptions, verifier and proof code are outside this count.', "",
             "A proof concerns the declared result within its domain. Exact error order, "
             "rollback, compute exhaustion and multi-call histories need separate evidence.", "",
             "| # | Program | Matched accepts | Matched rejects | OnlyIf | Works | Effect | Conditional proofs | Code lines | Promise lines | Property lines | Outside scope |",
             "|---:|---|---:|---:|---|---|---|---:|---:|---:|---:|---|"]
    for r in rows:
        statuses = " | ".join(r["claims"][key] for key in OBLIGATIONS)
        loc = r["implementation_lines"]
        lines.append(f'| {r["number"]} | {r["name"]} | {r["success"]} | {r["rejected"]} | {statuses} | '
                     f'{len(r["partial_properties"])} | {loc if loc is not None else "unknown"} | '
                     f'{r["promise_lines"]} | {r["property_lines"]} | {r["limits"]} |')
    lines.extend(["", "Rows 1 to 49 compare state, rejection and rollback against local models. "
                  "Row 50 compares with the pinned Lean Core image and state model. "
                  "The following differences are excluded from row 50.", ""])
    for diff in rows[-1]["differences"]:
        lines.append(f'- {diff["cases"]} × {diff["condition"]}. Rootbit {diff["rootbit"]}, Lean {diff["lean"]}.')
    domains = {}
    for row in rows + data["companions"]:
        for contract in row["contracts"] + row["partial_properties"]:
            domains.setdefault(contract["scope"], len(domains) + 1)
    lines.extend(["", "### Proof assumptions", ""])
    for scope, number in domains.items():
        lines.append(f"{number}. {scope}")
    for section, group, key in (("Three-part declarations", rows, "contracts"),
                                ("Conditional effects only", rows, "partial_properties"),
                                ("Companions outside all 50 rows", data["companions"], "contracts")):
        lines.extend(["", f"### {section}", ""])
        for row in group:
            for contract in row[key]:
                lines.append(f'- `{contract["path"]}` for {row["name"]}. '
                             f'{contract["lines"]} declaration lines. Scope {domains[contract["scope"]]}.')
        if not any(row[key] for row in group):
            lines.append("None.")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--lean", type=Path, help="clean pinned port checkout for source counts")
    args = parser.parse_args()
    matrix, scan = (json.loads((args.out / name).read_text(encoding="utf8"))
                    for name in ("matrix.json", "lean-scan.json"))
    result = report(matrix, scan, args.lean)
    summary = markdown(result)
    (args.out / "promises.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf8")
    (args.out / "promises.md").write_text(summary, encoding="utf8")


if __name__ == "__main__":
    main()
