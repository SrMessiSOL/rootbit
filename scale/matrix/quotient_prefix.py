"""Compare the two #105 Rootbit images and the Rust peer on the same receipts."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from scale.matrix import lending as ledger


def main(out):
    if not __debug__:
        raise RuntimeError("enable assertions")
    baseline = json.loads((out / "comparison.json").read_text())
    rows = baseline["cases"]
    assert len(rows) == 48 and [sum(row["cu"][p] for row in rows)
                               for p in ("scalar", "bounded", "rust")] == [3995050, 3991975, 332220]
    source = Path(ledger.__file__).with_suffix(".root").read_bytes()
    assert sha256(source).hexdigest() == baseline["rootbit_source"]
    routes = [(0, source.decode())]
    histories = list(ledger.histories(baseline["max_batch"]))
    print("\n### Reserve ledger with the prefix experiment\n")
    print("| Profile | ELF bytes | Success CU | Reject CU | Total | Lower / tied / higher CU |")
    print("|---|---:|---:|---:|---:|---:|")
    baseline["candidate"] = os.environ["HARNESS"]
    for profile in ("scalar", "bounded"):
        control = baseline["builds"][profile]
        options = control["options"]
        original = (out / (profile + ".so")).read_bytes()
        assert sha256(original).hexdigest() == control["sha256"]
        assert ledger.bundle(routes, **options) == original
        flags = dict(options, skip_quotient_zeros=True)
        image = ledger.bundle(routes, **flags)
        assert image == ledger.bundle(routes, **flags) and image != original
        proof = ledger.check_bundle(routes, image, records=True, reads=True, **flags)
        assert proof["elf_sha256"] == sha256(image).hexdigest()
        handler, = proof["handlers"]
        assert [(a["field"], a["offset"], a["stride"]) for a in handler["assignments"]] == [
            ("cash", 0, 24), ("shares", 8, 24)]
        assert [(r["account"], r["kind"], r["width"]) for r in handler["scalar_reads"]] == [
            ("book", "guarded", 8)] * 2
        name = profile + "_prefix"
        baseline["builds"][name] = dict(elf_bytes=len(image), sha256=proof["elf_sha256"], options=flags)
        (out / (name + ".so")).write_bytes(image)
        receipts = (t for h in histories for t in ledger.replay(h, image))
        for expected, (receipt, cost) in zip(rows, receipts, strict=True):
            assert receipt == {k:v for k,v in expected.items() if k != "cu"}, (name, receipt)
            expected["cu"][name] = cost
        ok, bad = (sum(r["cu"][name] for r in rows if (r["error"] is None) == flag)
                   for flag in (True, False))
        delta = [r["cu"][name] - r["cu"][profile] for r in rows]
        print(f"| {name} | {len(image)} | {ok} | {bad} | {ok+bad} | {sum(d < 0 for d in delta)} / "
              f"{delta.count(0)} / {sum(d > 0 for d in delta)} |")
    for r in rows:
        if r["label"] in ("fractional debt", "zero rate", "capacity 1000", "batch 22"):
            print(r["label"], r["step"], {k:r["cu"][k] for k in ("bounded", "bounded_prefix", "rust")})
    # Stack the two 22-instruction batches separately because they dominate total cost.
    for count in (False, True):
        part = [r for r in rows if (r["instructions"] == 22) == count]
        print(len(part), "transactions", {k:sum(r["cu"][k] for r in part)
                                         for k in ("bounded", "bounded_prefix", "rust")})
    (out / "prefix-ledger.json").write_text(json.dumps(baseline, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
