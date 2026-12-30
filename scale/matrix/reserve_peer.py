"""Compare the reserve ledger on identical signed histories. See LENDING.md."""
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import sys

from scale.matrix import lending as ledger


def digest(blob):
    return sha256(blob).hexdigest()


def negative_control(source, options, first):
    # A shared wrong field assignment must lose to the independent oracle,
    # even if both compiler profiles produce identical wrong effects.
    assert source.count("item.cash = next_cash") == 1
    bad = source.replace("item.cash = next_cash", "item.cash = next_shares")
    for active in (False, True):
        image = ledger.bundle([(0, bad)], **dict(options, scalar_cleanup=active))
        try:
            next(ledger.replay(first, image))
        except ValueError as exc:
            label, step, account, reason = exc.args[0]
            assert (label, step, account, reason) == (first.label, 0, ledger.LEFT, "unexpected write")
        else:
            raise ValueError("missed wrong cash update")


def main(out):
    if not __debug__:
        raise RuntimeError("assertions required")
    source = Path(ledger.__file__).with_suffix(".root").read_bytes()
    peer_source = Path(__file__).with_name("reserve.rs").read_bytes()
    baseline = ledger.measure()
    control = baseline["builds"]["combined"]
    routes = [(0, source.decode())]
    options = dict(control["options"], scalar_cleanup=True)
    candidate = ledger.bundle(routes, **options)
    proof = ledger.check_bundle(routes, candidate, records=True, reads=True, **options)
    assert proof["elf_sha256"] == digest(candidate)
    handler, = proof["handlers"]
    assert [(a["field"], a["offset"], a["stride"]) for a in handler["assignments"]] == [
        ("cash", 0, 24), ("shares", 8, 24)]
    assert [(s["account"], s["kind"], s["width"]) for s in handler["scalar_reads"]] == [
        ("book", "guarded", 8)] * 2
    assert candidate == ledger.bundle(routes, **options)
    (out / "scalar.so").write_bytes(candidate)
    rust = (out / "reserve.so").read_bytes()
    histories = list(ledger.histories(baseline["max_batch"]))
    negative_control(source.decode(), options, histories[0])
    rows = baseline["cases"]
    assert len(rows) == 48 and sum(r["error"] is not None for r in rows) == 29
    images = {"scalar": candidate, "rust": rust}
    # Retain both controls and change only the named arithmetic flags.
    for name, flags in (
        ("wide", dict(wide_ratio=True)),
        ("compact", dict(compact_ratios=True)),
        ("wide_compact", dict(wide_ratio=True, compact_ratios=True)),
        ("bounded", dict(wide_ratio=True, compact_ratios=True, path_bounds=True,
                         bounded_ratios=True, field_ranges=True)),
    ):
        trial = dict(options, **flags)
        image = ledger.bundle(routes, **trial)
        linked = ledger.check_bundle(routes, image, records=True, reads=True, **trial)
        assert image == ledger.bundle(routes, **trial)
        assert linked["elf_sha256"] == digest(image)
        selected, = linked["handlers"]
        for field, keys in (("assignments", ("field", "offset", "stride")),
                            ("scalar_reads", ("account", "kind", "width"))):
            assert [[a[k] for k in keys] for a in selected[field]] == [
                [a[k] for k in keys] for a in handler[field]]
        images[name] = image
        baseline["builds"][name] = dict(elf_bytes=len(image), sha256=digest(image), options=trial)
        (out / (name + ".so")).write_bytes(image)
    for name, image in images.items():
        receipts = (result for h in histories for result in ledger.replay(h, image))
        for row, (actual, cost) in zip(rows, receipts, strict=True):
            expected = {k: v for k, v in row.items() if k != "cu"}
            if actual != expected:
                raise ValueError((name, row["label"], row["step"], "receipt mismatch"))
            row["cu"][name] = cost
    baseline.update(compiler=os.environ["COMPILER"], harness=os.environ["HARNESS"],
                    python=platform.python_version(), solders=version("solders"),
                    rootbit_source=digest(source), rust_source=digest(peer_source),
                    negative_controls=2)
    baseline["builds"]["scalar"] = dict(elf_bytes=len(candidate), sha256=digest(candidate), options=options)
    baseline["builds"]["rust"] = dict(elf_bytes=len(rust), sha256=digest(rust), options="see toolchains.txt")
    (out / "comparison.json").write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf8")
    print("### Reserve ledger, 19 accepted transactions and 29 rejections")
    print("Two independent wrong-store probes detected. Token transfers and interest accrual are outside this model.\n")
    print("| Build | ELF bytes | Success CU | Reject CU | Lower / tied / higher CU vs combined |")
    print("|---|---:|---:|---:|---:|")
    for name in ("combined", *images):
        size = baseline["builds"][name]["elf_bytes"]
        ok, err = (sum(r["cu"][name] for r in rows if (r["error"] is None) == success)
                   for success in (True, False))
        delta = [r["cu"][name] - r["cu"]["combined"] for r in rows]
        print(f"| {name} | {size} | {ok} | {err} | {sum(d < 0 for d in delta)} / "
              f"{delta.count(0)} / {sum(d > 0 for d in delta)} |")
    print("\n| Probe | " + " | ".join(images) + " |")
    print("|---|" + "---:|" * len(images))
    for row in rows:
        if row["label"] in ("capacity 1000", "fractional debt", "wide conversion", "batch 22"):
            print(f"| {row['label']} step {row['step']} | " +
                  " | ".join(str(row["cu"][name]) for name in images) + " |")
    if len(candidate) > control["elf_bytes"] or any(r["cu"]["scalar"] > r["cu"]["combined"] for r in rows):
        raise ValueError("scalar cleanup regression")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
