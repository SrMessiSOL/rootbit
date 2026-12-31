"""Isolate arithmetic value numbering in the signed source profile, in Actions only."""
import argparse
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from rb import build_profile, operands
from rb.sbpf import ALU
from scale.matrix.run import ROOT, digest, inputs, measure_pair, require, summarize
from scale.matrix.unified import metrics

COMMUTATIVE = {ALU[op] for op in ("+", "*", "&", "|", "^")}


def unordered(base, left, right):
    if base in COMMUTATIVE:
        return base, frozenset((left, right))
    return base, left, right


def fresh(base, left, right):
    # Keep register copies, literal folding and all other optimizations.
    return object()


def controls():
    import z3
    from test_frame_registers import body

    x, y = z3.BitVecs("x y", 64)
    for op, fn in (("+", lambda a, b: a + b),
                   ("*", lambda a, b: a * b), ("&", lambda a, b: a & b),
                   ("|", lambda a, b: a | b), ("^", lambda a, b: a ^ b),
                   ("-", lambda a, b: a - b)):
        solver = z3.Solver()
        solver.set(timeout=10000)
        solver.add(z3.simplify(fn(x, y) != fn(y, x), som=True, sort_sums=True))
        expected = z3.unsat if ALU[op] in COMMUTATIVE else z3.sat
        require(solver.check() == expected, f"unexpected commutativity result for {op}")

    def count(key, op, reverse):
        c = body()
        c.mov(3, 2)
        c.alu(op, 3, 4, reg=True)
        d, s = (4, 2) if reverse else (2, 4)
        c.alu(op, d, s, reg=True)
        c.check("==", d, 0, 77)
        c.store(1, 72, 3)
        with patch.object(operands, "_expression_key", key):
            operands.reuse(c)
        return sum(row[0] == ALU[op] + 8 for row in c.insns)

    keys = (fresh, operands._expression_key, unordered)
    for op, reverse, expected in (("+", False, [2, 1, 1]), ("+", True, [2, 2, 1]),
                                  ("-", True, [2, 2, 2])):
        require([count(key, op, reverse) for key in keys] == expected, "insensitive arithmetic control")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    require(__debug__, "assertions required by the signed replay")
    controls()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    ref = json.loads(args.reference.read_bytes())
    require(ref["revision"] == revision and ref["experiment"] == build_profile.CHECKED,
            "expected the exact named build under test")
    groups = {"ordered_vs_disabled": [], "commutative_vs_ordered": []}
    for program, prior in zip(inputs(set(range(1, 50))), ref["workloads"], strict=True):
        source = (ROOT / program.path).read_bytes()
        blob, compiler = build_profile.prepare(source.decode(), {})
        named = compiler.build()[0]
        require(digest(named) == prior["test_sha256"] and digest(blob) == prior["verification"]["ir_sha256"],
                f"{program.name}: different named build")
        for key, rows in ((fresh, groups["ordered_vs_disabled"]), (unordered, groups["commutative_vs_ordered"])):
            # Only this single-threaded research process substitutes keys.
            # No CLI mode or deployable experiment artifacts are created.
            with patch.object(operands, "_expression_key", key):
                same, variant = build_profile.prepare(source.decode(), {})
                require(blob == same, "lowering changed")
                other = variant.build()[0]
            images = (other, named) if key is fresh else (named, other)
            row = measure_pair(program, source, images, dict(ir_sha256=digest(blob)))
            summarize(row)
            require(row["fixture"] == prior["fixture"], f"{program.name}: changed signed fixture")
            for case, original in zip(row["cases"], prior["cases"], strict=True):
                require(case["test_cu" if key is fresh else "base_cu"] == original["test_cu"],
                        f"{program.name}: changed named CU")
                case["delta"] = case["test_cu"] - case["base_cu"]
            rows.append(row)
    summary = {label: metrics(rows) for label, rows in groups.items()}
    for label, result in summary.items():
        require((result["programs"], result["cases"]) == (49, 278), "missing signed cases")
        print("arithmetic_reuse", label, json.dumps(result, sort_keys=True))
        print("changed_images", label, [r["name"] for r in groups[label] if r["base_sha256"] != r["test_sha256"]])
    args.out.write_text(json.dumps(dict(revision=revision, summary=summary, comparisons=groups), indent=2) + "\n")


if __name__ == "__main__":
    main()
