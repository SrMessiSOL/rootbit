"""Signed, paired frame-value experiment for Actions. Run with --out report.json.

Only frame_values changes within each pair. Keep the 49 standalone programs,
two dispatch programs and two native loops separate. These finite replays
measure static direct frame instructions and per-transaction LiteSVM CU.
"""
import argparse
from importlib.metadata import version
import json
from pathlib import Path
import platform
import subprocess

from rb.compiler import Compiler
from rb.dispatch import bundle
from scale.matrix import unified as u
from scale.matrix.checked_trials import TRIALS
from scale.matrix.run import ROOT, digest, require
from tests import test_frame_examples as examples
from tools.profile_elf import profile


BASE = TRIALS["bounds"]
PROFILES = (BASE, dict(BASE, frame_values=True))
DISPATCH = dict(examples.PROFILES["frame"], source_reuse=True)
ROUTES = (DISPATCH, dict(DISPATCH, frame_values=True))


class RouteIR:
    """Record the exact IR consumed by the dispatch rebuild, including any fallback."""
    def __init__(self):
        self.outlined, self.native, self.hashes = [], {}, {}

    def compiler(self, source, blob, typed, program):
        require(source not in self.hashes, "duplicate dispatch handler")
        self.hashes[source] = digest(blob)
        return Compiler(program)

    def place(self, source, start, size, retained):
        require(source in self.hashes and size > 0, "missing dispatch handler")


def dispatch(name, tag, source, wrong, step, widths, directed, options=ROUTES):
    model = examples.FrameExamples()
    vectors = directed + list(examples.samples(tag))
    require(len(vectors) == 74 and source != wrong, f"{name}: missing cases")
    images, receipts, controls, hashes = [], [], [], []
    for opts in options:
        image = bundle([(tag, source)], **opts)
        trace = RouteIR()
        require(image == bundle([(tag, source)], _trace=trace, **opts), f"{name}: non-reproducible ELF")
        hashes.append(trace.hashes[source])
        images.append(image)
        receipts.append(model.replay(image, tag, step, widths, vectors))
        bad = bundle([(tag, wrong)], **opts)
        with model.assertRaisesRegex(AssertionError, "wrong state rounded"):
            model.replay(bad, tag, step, widths, vectors[:1])
        controls.append(digest(bad))
    require(hashes[0] == hashes[1], f"{name}: dispatch IR changed")
    cases = []
    for a, b in zip(*receipts, strict=True):
        old, new = a.pop("cu"), b.pop("cu")
        require(a == b, f"{name}: different signed receipt {a['name']}")
        cases.append(dict(a, label=a["name"], success=a["error"] is None, base_cu=old, test_cu=new))
    base, trial = images
    return u.record(dict(name=name, number=tag, path="tests/test_frame_examples.py", source="dispatch",
                         source_sha256=digest(source.encode()), cases=cases,
                         verification=dict(rejected_wrong_writes=controls, ir_sha256=hashes[0]),
                         base_bytes=len(base), test_bytes=len(trial),
                         base_sha256=digest(base), test_sha256=digest(trial),
                         base_profile=profile(base), test_profile=profile(trial)))


def totals(rows):
    result = u.metrics(rows)
    for mode in ("base", "test"):
        for field in ("stack_loads", "stack_stores"):
            result[f"{mode}_{field}"] = sum(row[f"{mode}_profile"][field] for row in rows)
    return result


def compare(profiles=PROFILES, dispatch_options=ROUTES):
    require(__debug__, "the VM oracles require assertions")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    archive = json.loads((u.word_small.PEERS / "expected.json").read_bytes())
    rows = u.matrix(archive, profiles)
    native = u.loops(profiles)
    routes = [
        dispatch("vault_deposit", 7, examples.DEPOSIT, examples.DEPOSIT.replace("+ minted", "+ amount"),
                 examples.deposit, (16, 16), examples.DEPOSITS, dispatch_options),
        dispatch("weighted_payout", 8, examples.PAYOUT, examples.PAYOUT.replace("+ paid", "+ grant"),
                 examples.payout, (8, 16, 16, 8), examples.PAYOUTS, dispatch_options),
    ]
    stats = dict(matrix=totals(rows), dispatch=totals(routes), loops=u.metrics(list(native.values())))
    return dict(revision=revision, python=platform.python_version(), solders=version("solders"),
                z3=version("z3-solver"), control=profiles[0], experiment=profiles[1],
                lowering=u.word_small.LOWERING, dispatch_options=dispatch_options, seed=examples.SEED,
                summary=stats, workloads=rows, dispatch=routes, loops=native,
                negative_control=u.negative_control(profiles))


def all_rows(report):
    return [*report["workloads"], *report["dispatch"], *report["loops"].values()]


def check(report):
    stats = report["summary"]
    require((stats["matrix"]["cases"], stats["matrix"]["accepted"]) == (278, 151),
            "incomplete matrix replay")
    regressions = [r["name"] for r in all_rows(report) if r["decision"] == "retain"]
    require(not regressions, f"ELF or individual transaction CU grew in {regressions}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    report = compare()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("frame_values", json.dumps(report["summary"], sort_keys=True), flush=True)
    check(report)


if __name__ == "__main__":
    main()
