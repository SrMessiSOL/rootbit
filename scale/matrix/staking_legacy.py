"""Optional comparison against the local Rust program with 168-byte pools."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from rb.dispatch import bundle
from scale.matrix.staking_pool import OPTIONS, exercise, require, routes, snapshot


RUST = "4b3d47ef4fff3511771b9600bc6c1b186409dbd26654a989890c07f75d164b4e"


def contract(handlers):
    tag, original = handlers[-1]
    require(tag == 5, "expected the recovery handler")
    source = original
    for field in ("total", "active"):
        guard = f"require pool.{field} == 0"
        require(source.count(guard + "\n") == 1, "expected one plain recovery check")
        source = source.replace(guard + "\n", guard + " else 16\n")
    return [*handlers[:-1], (tag, source)], {source: {"custom.16": "InvalidArgument"}}


def compare(original, candidate, rust):
    effects = lambda row: {k: v for k, v in row.items() if k not in ("status", "cu")}
    require(effects(original) == effects(candidate) == effects(rust), "different effects")
    require(candidate["status"] == rust["status"], "candidate status mismatch")
    denied = rust["status"] != "ok"
    if denied:
        require(rust["tag"] == 5 and rust["status"] == "InvalidArgument"
                and original["status"] == "Custom(13)", "unexpected baseline rejection")
    else:
        require(original["status"] == "ok", "baseline failed")
    return dict(**effects(rust), original_error=original["status"], status=rust["status"],
                original_cu=original["cu"], candidate_cu=candidate["cu"], rust_cu=rust["cu"])


def measure(source, mint_dir, rust):
    require(sha256(rust).hexdigest() == RUST, "unexpected reference, expected the 168-byte pilot")
    mint = snapshot(mint_dir)
    handlers = routes(source)
    adapted, errors = contract(handlers)
    options = dict(OPTIONS, nested=False, long_dispatch=True, compact_predicates=True,
                   signed_word=True, reuse_literals=True, compact_scan=True)
    # Keep compiler options identical. The only change is the source error policy.
    original = bundle(handlers, **options)
    candidate = bundle(adapted, **options, handler_errors=errors)
    rows = []
    for phase in (0, 1):
        for seed in range(12):
            runs = [exercise(image, mint, phase, seed, legacy=True, rejection=error)
                    for image, error in ((original, 13), (candidate, "InvalidArgument"),
                                         (rust, "InvalidArgument"))]
            require(len(runs[0]) == 17, "incomplete history")
            for i, receipts in enumerate(zip(*runs, strict=True)):
                rows.append(dict(phase=phase, seed=seed, step=i, **compare(*receipts)))
    require(len(rows) == 408 and sum(c["status"] != "ok" for c in rows) == 48,
            "unexpected legacy coverage")
    return dict(options=options, builds={k: dict(elf_bytes=len(im), sha256=sha256(im).hexdigest())
                for k, im in (("original", original), ("candidate", candidate), ("rust", rust))},
                cases=rows)


def summary(report):
    lines = ["### Legacy staking with 168-byte pools", "",
             "The candidate assigns an explicit error to two recovery checks in a local "
             "source variant. The original retains all 48 error differences. This replay "
             "does not test the 184-byte pool or any live deployment.", "",
             "| Outcome | Count | Original CU | Candidate CU | Rust CU | Candidate slower than Rust |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for status in ("ok", "InvalidArgument"):
        cases = [r for r in report["cases"] if r["status"] == status]
        sums = [str(sum(c[k + "_cu"] for c in cases)) for k in ("original", "candidate", "rust")]
        slower = sum(c["candidate_cu"] > c["rust_cu"] for c in cases)
        lines.append(f'| {status} | {len(cases)} | {" | ".join(sums)} | {slower} |')
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--mint-dir", type=Path, required=True)
    parser.add_argument("--rust", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    require(not any(args.out.resolve().is_relative_to(p.resolve()) for p in (args.source, args.mint_dir)),
            "write outside fixture directories")
    data = measure(args.source, args.mint_dir, args.rust.read_bytes())
    args.out.mkdir(exist_ok=True, parents=True)
    (args.out / "staking-legacy.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
    (args.out / "staking-legacy.md").write_text(summary(data), encoding="utf8")
