"""Recheck the same dispatch histories independently of the byte attribution."""
import json
import os
from pathlib import Path
import sys

from scale.matrix.reuse_ledger import digest, examples, ledger, profile, replay


def compare(out, name, ref, tag, source, execute):
    control = ref["builds"]["reuse"]
    routes = [(tag, source)]
    flags = dict(control["options"], fused_borrow=True)
    assert flags["word_quotients"] and flags["source_reuse"]
    assert digest(source.encode()) == ref["source_sha256"]
    assert digest(ledger.bundle(routes, **control["options"])) == control["sha256"]
    raw = ledger.bundle(routes, **flags)
    assert raw == ledger.bundle(routes, **flags)
    image = dict(options=flags, **profile(raw))
    receipts, checks = execute(routes, raw, flags)
    cases = []
    for prior, actual in zip(ref["cases"], receipts, strict=True):
        old = prior["reuse_cu"]
        expected = {k: v for k, v in prior.items() if k not in ("reuse_cu", "frame_cu", "delta")}
        new = actual.pop("cu")
        assert json.loads(json.dumps(actual)) == expected, name
        cases.append(dict(actual, base_cu=old, test_cu=new, delta=new-old))
    lower, equal, higher = (sum(op(c["delta"]) for c in cases)
                            for op in (lambda d: d < 0, lambda d: d == 0, lambda d: d > 0))
    print("fused", name, "ELF", control["elf_bytes"], len(raw), "CU",
          sum(c["base_cu"] for c in cases), sum(c["test_cu"] for c in cases),
          "lower / equal / higher", lower, equal, higher, flush=True)
    (out / ("fused-" + name + ".so")).write_bytes(raw)
    return dict(source_sha256=ref["source_sha256"], base=control, candidate=image,
                cases=cases, checks=checks, lower=lower, equal=equal, higher=higher)


def main(out):
    if not __debug__:
        raise RuntimeError("signed comparisons require assertions")
    old = json.loads((out / "reuse-ledger.json").read_bytes())
    words = json.loads((out / "word-ledger.json").read_bytes())
    assert old["revision"] == words["word_revision"] == os.environ["HARNESS"]
    refs = old["programs"]
    result = {}

    def reserve(routes, image, flags):
        proof = ledger.check_bundle(routes, image, records=True, reads=True, **flags)
        assert proof["elf_sha256"] == digest(image)
        handler, = proof["handlers"]
        writes, reads = handler["assignments"], handler["scalar_reads"]
        assert [(a["field"], a["offset"], a["stride"]) for a in writes] == [
            ("cash", 0, 24), ("shares", 8, 24)]
        assert [(s["account"], s["header"], [s["pc"]]) for s in handler["sites"]] == [
            ("book", 64, a["pcs"]) for a in writes]
        assert [(a["account"], a["kind"], a["width"]) for a in reads] == [
            ("book", "guarded", 8)] * 2
        rows = words["cases"]
        costs = replay(image, list(ledger.histories(words["max_batch"])), rows)
        return [dict(r, cu=n) for r, n in zip(rows, costs, strict=True)], dict(writes=writes, reads=reads)

    source = Path(ledger.__file__).with_suffix(".root").read_bytes().decode()
    result["reserve"] = compare(out, "reserve", refs["reserve"], 0, source, reserve)
    vm = examples.FrameExamples()
    for name, tag, source, oracle, widths, directed in (
        ("vault_deposit", 7, examples.DEPOSIT, examples.deposit, (16, 16), examples.DEPOSITS),
        ("weighted_payout", 8, examples.PAYOUT, examples.payout, (8, 16, 16, 8), examples.PAYOUTS),
    ):
        def independent(routes, image, flags):
            cases = directed + list(examples.samples(tag))
            wrong = source.replace("+ minted", "+ amount").replace("+ paid", "+ grant")
            assert wrong != source
            bad = ledger.bundle([(tag, wrong)], **flags)
            with vm.assertRaisesRegex(AssertionError, "wrong state rounded"):
                vm.replay(bad, tag, oracle, widths, cases[:1])
            return vm.replay(image, tag, oracle, widths, cases), dict(wrong_write_sha256=digest(bad))

        result[name] = compare(out, name, refs[name], tag, source, independent)
    report = dict(revision=old["revision"], seed=examples.SEED, programs=result)
    (out / "fused-ledger.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    for name, row in result.items():
        assert row["candidate"]["elf_bytes"] < row["base"]["elf_bytes"], name
        assert row["lower"] and not row["higher"], name


if __name__ == "__main__":
    main(Path(sys.argv[1]))
