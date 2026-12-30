"""Compare source reuse with the #113 frame builds on three dispatch programs.

The reserve must retain the two checked position writes and guarded reads.
Each signed execution must agree with the independent ledger or integer
model, including the first error, fees, prior commits and rollback. Reject
any larger ELF or individual CU increase. Ties are valid observations.

In Actions run python -B -u -m scale.matrix.reuse_ledger ../results after
word_ledger. These finite histories exclude token transfers and interest.
"""
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

from scale.matrix.word_ledger import ROOT, digest, ledger, replay
from tests import test_frame_examples as examples
from tools.profile_elf import profile


# #113 Actions run 52836216094, with identical frame images to #112.
PINS = {
    "reserve": ("220012440a4f28a7cec949ab6d8faacbf3b16e73bad8123c0d549f36c6913fbe", 135240),
    "vault_deposit": ("0ac82252e18ed8a733eb7c6bc154e903f6b174917e3b3d5db9ac756542eaacf9", 101608),
    "weighted_payout": ("53e7778f5edee721adf5276e453f512bd909deecefa62bdb0855dd676f5e07a1", 72567),
}


def builds(name, routes, options):
    assert options["frame_registers"] and not options.get("source_reuse")
    for mode, flags in (("frame", options), ("reuse", dict(options, source_reuse=True))):
        raw = ledger.bundle(routes, **flags)
        assert raw == ledger.bundle(routes, **flags), (name, mode)
        if mode == "frame":
            assert digest(raw) == PINS[name][0], name
        yield mode, raw, dict(options=flags, **profile(raw))


def comparison(name, source, images, cases):
    for row in cases:
        row["delta"] = row["reuse_cu"] - row["frame_cu"]
    counts = [sum(r["delta"] < 0 for r in cases), sum(r["delta"] == 0 for r in cases),
              sum(r["delta"] > 0 for r in cases)]
    costs = [sum(r[key] for r in cases) for key in ("frame_cu", "reuse_cu")]
    sizes = [images[k]["elf_bytes"] for k in ("frame", "reuse")]
    assert costs[0] == PINS[name][1], (name, costs)
    print(name, "ELF bytes", *sizes, "CU", *costs, "lower / equal / higher", *counts)
    return dict(source_sha256=digest(source), builds=images, cases=cases,
                delta_bytes=sizes[1]-sizes[0], delta_cu=costs[1]-costs[0],
                cheaper=counts[0], tied=counts[1], slower=counts[2])


def reserve(out, revision):
    prior = json.loads((out / "word-ledger.json").read_bytes())
    assert prior["word_revision"] == revision
    source = Path(ledger.__file__).with_suffix(".root").read_bytes()
    assert digest(source) == prior["rootbit_source"]
    routes = [(0, source.decode())]
    rows = prior["cases"]
    assert len(rows) == 48 and sum(r["error"] is None for r in rows) == 19
    histories = list(ledger.histories(prior["max_batch"]))
    cases = [{k: v for k, v in r.items() if k != "cu"} for r in rows]
    original = prior["builds"]["bounded_frame"]
    images = {}
    for mode, raw, info in builds("reserve", routes, original["options"]):
        if mode == "frame":
            assert raw == (out / "bounded_frame.so").read_bytes()
            assert info["sha256"] == original["sha256"]
        proof = ledger.check_bundle(routes, raw, records=True, reads=True, **info["options"])
        assert proof["elf_sha256"] == info["sha256"]
        handler, = proof["handlers"]
        writes, reads = handler["assignments"], handler["scalar_reads"]
        assert [(m["field"], m["offset"], m["stride"]) for m in writes] == [
            ("cash", 0, 24), ("shares", 8, 24)]
        assert [(s["account"], s["header"], [s["pc"]]) for s in handler["sites"]] == [
            ("book", 64, m["pcs"]) for m in writes]
        assert [(s["account"], s["kind"], s["width"]) for s in reads] == [
            ("book", "guarded", 8)] * 2
        images[mode] = dict(info, assignments=writes, reads=reads)
        costs = replay(raw, histories, rows)
        if mode == "frame":
            assert costs == [r["cu"]["bounded_frame"] for r in rows]
        else:
            (out / "bounded_reuse.so").write_bytes(raw)
        for row, cost in zip(cases, costs, strict=True):
            row[mode + "_cu"] = cost
    return comparison("reserve", source, images, cases)


def independent(name, tag, source, wrong, step, widths, directed):
    model = examples.FrameExamples()
    vectors = directed + list(examples.samples(tag))
    assert len(vectors) == 74 and wrong != source
    images, receipts = {}, []
    for mode, raw, info in builds(name, [(tag, source)], examples.PROFILES["frame"]):
        images[mode] = info
        receipts.append(model.replay(raw, tag, step, widths, vectors))
        bad = ledger.bundle([(tag, wrong)], **info["options"])
        with model.assertRaisesRegex(AssertionError, "wrong state rounded"):
            model.replay(bad, tag, step, widths, vectors[:1])
        info["wrong_write_sha256"] = digest(bad)
    cases = []
    for a, b in zip(*receipts, strict=True):
        assert a == dict(b, cu=a["cu"]), a["name"]
        row = dict(a, reuse_cu=b["cu"])
        row["frame_cu"] = row.pop("cu")
        cases.append(row)
    return comparison(name, source.encode(), images, cases)


def main(out):
    if not __debug__:
        raise RuntimeError("the signed replay requires assertions")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    assert revision == os.environ["HARNESS"]
    assert Path(ledger.bundle.__code__.co_filename).resolve().is_relative_to(ROOT)
    programs = {
        "reserve": reserve(out, revision),
        "vault_deposit": independent("vault_deposit", 7, examples.DEPOSIT,
                                     examples.DEPOSIT.replace("+ minted", "+ amount"),
                                     examples.deposit, (16, 16), examples.DEPOSITS),
        "weighted_payout": independent("weighted_payout", 8, examples.PAYOUT,
                                       examples.PAYOUT.replace("+ paid", "+ grant"),
                                       examples.payout, (8, 16, 16, 8), examples.PAYOUTS),
    }
    report = dict(revision=revision, reference_run=52836216094, python=platform.python_version(),
                  solders=version("solders"), z3=version("z3-solver"), seed=examples.SEED,
                  wrong_writes_rejected=4, programs=programs)
    (out / "reuse-ledger.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    for name, result in programs.items():
        assert result["delta_bytes"] <= 0 and not result["slower"], name


if __name__ == "__main__":
    main(Path(sys.argv[1]))
