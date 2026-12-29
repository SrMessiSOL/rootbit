"""Measure local range policies and replay the active Lean Core benchmark."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from importlib.metadata import version

from rb import ir
from rb.compiler import compile_program
from scale.matrix.comparison import catalog, paired, ROOT
from scale.matrix.previous import validate
from scale.matrix.report import save
from tools.profile_elf import profile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def measure(program):
    source = (ROOT / program.path).read_bytes()
    blob = ir.encode(source.decode("utf8"))
    control, ranges, candidate = [
        compile_program(blob, compact_math=True, register_alloc=True,
                        typed_ranges=typed, word_proofs=proofs)[0]
        for typed, proofs in ((False, False), (True, False), (True, True))]
    record = dict(ir_sha256=digest(blob), ranges_only_sha256=digest(ranges),
                  ranges_only_bytes=len(ranges))
    result = measure_pair(program, source, (control, candidate), record)
    # An identical image on identical inputs needs no second VM invocation.
    prior = result if ranges == candidate else measure_pair(program, source, (candidate, ranges), {})
    reductions = []
    for row, old in zip(result["cases"], prior["cases"], strict=True):
        require(row["tx_sha256"] == old["tx_sha256"], "different signed range control")
        reductions.append(old["test_cu"] - row["test_cu"])
    require(len(candidate) <= len(ranges) and min(reductions) >= 0, "word proof regression")
    record["word_cu_saved"] = reductions
    return result


def measure_pair(program, source, images, verification):
    # This harness also checks inner instructions, fees, owner, lamports and rollback.
    from tests.test_compact_families import execute
    cases = []
    for c in program.cases:
        (a, base_cu), (b, test_cu) = (execute(image, c.data, c.before) for image in images)
        require(a == b, f"receipt mismatch in {c.label}")
        error = (None if c.error is None else
                 f"TransactionErrorInstructionError((0, Tagged(InstructionErrorCustom({c.error}))))")
        require(a[:2] == (error, c.after), f"wrong outcome in {c.label}: {a[:2]!r}")
        require(c.error is None or c.before == c.after, "bad rollback oracle")
        cases.append(dict(label=c.label, success=c.error is None, custom=c.error,
                          tx_sha256=digest(a[3]), initial_sha256=digest(c.before),
                          state_sha256=digest(c.after), fee=a[2],
                          base_cu=base_cu, test_cu=test_cu))
    return dict(number=program.number, name=program.name, scope=program.scope,
                source=program.source, path=program.path, source_sha256=digest(source),
                base_bytes=len(images[0]), test_bytes=len(images[1]),
                base_sha256=digest(images[0]), test_sha256=digest(images[1]),
                cases=cases, verification=verification,
                base_profile=profile(images[0]), test_profile=profile(images[1]))


def summarize(row, previous=None):
    cases = row["cases"]
    ok = sum(c["success"] for c in cases)
    require(0 < ok < len(cases), "need successful and rejected transactions")
    require(all(type(c["success"]) is bool and type(c[k]) is int and c[k] >= 0
                for c in cases for k in ("base_cu", "test_cu")), "invalid measurement")
    row.update(success=ok, rejected=len(cases) - ok)
    row["compute"] = {}
    for mode in ("base", "test"):
        for group, success in (("ok", True), ("fail", False)):
            costs = sorted(c[mode + "_cu"] for c in cases if c["success"] == success)
            key = mode + "_" + group
            row[key] = sum(costs)
            row["compute"][key] = dict(median=median(costs), p95=costs[(95*len(costs)-1)//100],
                                       maximum=costs[-1])
    differences = [c["test_cu"] - c["base_cu"] for c in cases]
    row["slower"] = sum(d > 0 for d in differences)
    row["max_increase"] = max([0] + differences)
    # A recommendation for this corpus only. Never rewrite compiler defaults.
    if (row["test_bytes"] > row["base_bytes"] or row["slower"]
            or row["verification"].get("slower_including_controls", 0)):
        row["decision"] = "retain"
    elif row["test_bytes"] < row["base_bytes"] or min(differences) < 0:
        row["decision"] = "improved"
    else:
        row["decision"] = "flat"
    # Never compare a new workload with a previous specimen of a different shape.
    identity = [row["number"], row["path"], row.get("source_sha256"), row["source"],
                [{k: v for k, v in c.items() if k not in ("base_cu", "test_cu", "lean_cu")} for c in cases]]
    row["fixture"] = digest(json.dumps(identity, sort_keys=True).encode())
    if previous and previous["fixture"] == row["fixture"]:
        row["since"] = {k: row[k] - previous[k] for k in ("test_bytes", "test_ok", "test_fail")}
        if "costs" in previous:
            for success, key in ((True, "test_ok"), (False, "test_fail")):
                subtotal = sum(cost for c, cost in zip(cases, previous["costs"], strict=True)
                               if c["success"] == success)
                require(subtotal == previous[key], f"previous {key} disagrees with case costs")
            deltas = [c["test_cu"] - prior
                      for c, prior in zip(cases, previous["costs"], strict=True)]
            row["prior_slower"] = sum(d > 0 for d in deltas)
            row["prior_max_increase"] = max(0, max(deltas))
            row["prior_regressions"] = [{"label": c["label"], "delta": d}
                                        for c, d in zip(cases, deltas) if d > 0]
    return row


def check_previous(rows):
    """Require comparable evidence before checking every case and each ELF."""
    missing = [r["number"] for r in rows if "prior_slower" not in r]
    if not rows or missing:
        raise SystemExit(f"Missing previous fixture or case costs for workloads {missing}.")
    slower = sum(r["prior_slower"] for r in rows)
    larger = [r["number"] for r in rows if r["since"]["test_bytes"] > 0]
    if slower or larger:
        raise SystemExit(f"{slower} calls exceeded the previous CU cost. Larger ELF workloads {larger}. "
                         "See since and prior_regressions in matrix.json.")


def selected(spec):
    selected_ids = set()
    for part in spec.split(","):
        start, sep, end = part.partition("-")
        lo, hi = int(start), int(end if sep else start)
        require(1 <= lo <= hi <= 50, "use numbers 1..50")
        selected_ids.update(range(lo, hi + 1))
    return selected_ids


def inputs(ids):
    if min(ids) <= 20:
        from . import simple
        yield from simple.programs()
    if ids.intersection(range(21, 41)):
        from . import medium
        yield from medium.programs()
    if ids.intersection(range(41, 50)):
        from . import advanced
        yield from advanced.programs()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lean", type=Path, default=ROOT.parent / "lean",
                        help="clean percolator-rootbit checkout pinned to the Lean Core port")
    parser.add_argument("--out", type=Path, default=ROOT.parent / "report")
    parser.add_argument("--only", default="1-50")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--previous-sha", help="expected full revision of the previous snapshot")
    parser.add_argument("--fail-on-slower", action="store_true",
                        help="require complete history and reject any per-case CU or ELF increase")
    args = parser.parse_args()
    require(__debug__, "assertions required for the VM harness")
    ids = selected(args.only)
    if args.previous_sha and not args.previous:
        parser.error("--previous-sha requires --previous")
    if args.fail_on_slower and (not args.previous or not args.previous_sha or len(ids) != 50):
        parser.error("--fail-on-slower requires --previous, --previous-sha and all 50 workloads")
    out = args.out.resolve()
    if 50 in ids:
        require(not out.is_relative_to(args.lean.resolve()), "keep reports outside the pinned checkout")
    out.mkdir(parents=True, exist_ok=True)
    previous = json.loads(args.previous.read_text()) if args.previous else {}
    if args.previous_sha:
        validate(previous, args.previous_sha, strict=args.fail_on_slower)
    before = {r["number"]: r for r in previous.get("rows", [])}
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)
    current = sha + ("+local" if dirty else "")
    if os.getenv("GITHUB_ACTIONS") == "true":
        require(not dirty, "CI requires an unmodified compiler checkout")
    report = dict(schema=1, revision=current, previous=previous.get("revision"),
                  python=sys.version.split()[0], solders=version("solders"), rows=[], errors={})
    rows, errors = report["rows"], report["errors"]

    def attempt(key, fn):
        try:
            return fn()
        except Exception as ex:
            import traceback
            traceback.print_exc()
            errors[str(key)] = f"{type(ex).__name__}: {ex}"

    def record(row):
        number = row["number"]
        rows.append(summarize(row, before.get(number)))
        print(number, row["name"], row["decision"], row["base_bytes"], row["test_bytes"], flush=True)
        if row.get("prior_slower"):
            print("Slower than previous push", number, row["prior_slower"],
                  "worst increase", row["prior_max_increase"], "CU")

    for p in inputs(ids):
        if p.number in ids:
            attempt(p.number, lambda: record(measure(p)))
    if 50 in ids:
        def core():
            from scale.matrix.lean import matrix_row
            # A fresh process resets the reference's unique account sequence.
            subprocess.run([sys.executable, "-I", "-B", "scale/matrix/lean_scan.py",
                            "--port", str(args.lean.resolve()), "--out", str(out), "--scalars"],
                           cwd=ROOT, check=True)
            record(matrix_row(json.loads((out / "lean-scan.json").read_text(encoding="utf8")), current))
        attempt(50, core)
    if ([r["number"] for r in rows] != sorted(ids)
            or len({r["path"] for r in rows}) != len(ids)
            or len({r.get("source_sha256", r["path"]) for r in rows}) != len(ids)):
        errors["coverage"] = "Missing, out-of-order or duplicate workloads"
    report["catalog"] = attempt("archive", catalog)
    report["auxiliary"] = attempt("paired", paired)
    save(out, report)
    comparable = [r for r in rows if "prior_slower" in r]
    print("Matched previous programs", len(comparable),
          "slower calls", sum(r["prior_slower"] for r in comparable))
    if errors:
        raise SystemExit("Matrix incomplete. Read summary.md and the job log.")
    if args.fail_on_slower:
        check_previous(rows)


if __name__ == "__main__":
    main()
