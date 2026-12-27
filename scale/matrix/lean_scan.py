"""Measure the optional scan on the existing pinned Core replay.

Run as a separate isolated process. Retain the original suite, image pins,
strict errors, CPI and state checks. Observe inputs on the control run.
Then run the same cases against independently linked candidates and
the original Lean ELF. Never write a port or substitute a reference hash.
"""

import argparse
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch


def check_handlers(control, candidate, report):
    # Only the dispatcher may change. Compare every byte from the first
    # handler to the last shared instruction, allowing uniform relocation.
    handlers = report["handlers"]
    first = min(h["start"] for h in handlers)
    tail = candidate[120 + 8 * first:]
    if not tail or not control.endswith(tail):
        raise ValueError("handler or shared code changed")
    if (sum(len(h["sites"]) for h in handlers) != 41
            or sum(len(h["scalar_reads"]) for h in handlers) != 93):
        raise ValueError("different number of linked memory sites")


def full_records(calls, failure, create):
    # A system create instruction is charged but never runs our decoder.
    # A failing instruction still scans its accounts. Later ones do not.
    executed = calls if failure is None else calls[:failure + 1 - int(create)]
    return sum(len(set(call.keys)) for call in executed)


def inventory(report):
    fields = ("sites", "scalar_reads", "key_sites", "lookups", "group_passes")
    return [(h["selectors"], *(None if h[key] is None else len(h[key]) for key in fields))
            for h in report["handlers"]]


def compare_scalars(rows, observed, replay, images):
    for row, (args, kwargs, (_, lean_cu)) in zip(rows, observed, strict=True):
        cost, repeated = replay(*args[:-1], images, **kwargs)
        if repeated != lean_cu or cost > row["after"]:
            raise ValueError((row["label"], "unexpected scalar cost", row["after"], cost, lean_cu, repeated))
        row["scalar_cu"] = cost


def measure(port, *, scalars=False):
    from scale.matrix import lean

    lean.check_port(port)
    os.environ["ROOTBIT_HOME"] = str(lean.ROOT)
    core = port / "lean_core"
    sys.path.insert(0, str(core))
    import check

    if Path(check.__file__).resolve() != core / "check.py":
        raise ValueError("unexpected checker")
    # The pin exposes no standalone route or history factory. Observe the
    # arguments without replacing any result or editing the checkout.
    transcript = io.StringIO()
    observed = []
    replay = check.replay

    def record(*args, **kwargs):
        costs = replay(*args, **kwargs)
        observed.append((args, kwargs, costs))
        return costs

    argv = ["check.py", "--lean-elf", str(core / "fixtures/core-54c7ebe.elf")]
    with (redirect_stdout(transcript), patch.object(sys, "argv", argv),
          patch.object(check, "bundle", wraps=check.bundle) as link,
          patch.object(check, "trade_limits", wraps=check.trade_limits) as limits,
          patch.object(check, "replay", record)):
        check.main()
    lean.parse(transcript.getvalue())
    link.assert_called_once()
    limits.assert_called_once()
    routes, = link.call_args.args
    options = dict(link.call_args.kwargs, compact_scan=True)
    candidate = check.bundle(routes, **options)
    report = check.check_bundle(routes, candidate, reads=True, **options)
    control, reference = limits.call_args.args[0]
    if (sha256(control).hexdigest() != lean.ROOTBIT_SHA
            or sha256(reference).hexdigest() != lean.LEAN_SHA or len(candidate) >= len(control)):
        raise ValueError("unexpected control or candidate size")
    check_handlers(control, candidate, report)
    images = [candidate, reference]
    rows = []
    for args, kwargs, (before, lean_cu) in observed:
        name, calls, failure, initial, _, _, _, pfl, original = args
        if original != [control, reference]:
            raise ValueError("unexpected replay images")
        after, repeated = replay(*args[:-1], images, **kwargs)
        create = pfl in initial and initial[pfl] is None
        records = full_records(calls, failure, create)
        if repeated != lean_cu or before - after != 2 * records:
            raise ValueError((name, "unexpected cost", before, after, records, lean_cu, repeated))
        rows.append(dict(label=name, group=kwargs.get("gap") or ("commit" if failure is None else "rollback"),
                         full_records=records, before=before, after=after))
    if Counter(r["group"] for r in rows) != dict(commit=386, rollback=444, readonly=14, absent=22):
        raise ValueError("incomplete signed replay")
    # The three unsupported trades have an independent state and error
    # oracle but no per-transaction CU return value. Keep them unscored.
    check.trade_limits(images, *limits.call_args.args[1:])
    extra = {}
    if scalars:
        flags = dict(options, compact_predicates=True, signed_word=True, reuse_literals=True)
        combined = check.bundle(routes, **flags)
        verified = check.check_bundle(routes, combined, reads=True, **flags)
        if inventory(report) != inventory(verified) or len(combined) >= len(candidate):
            raise ValueError("unexpected scalar inventory or size")
        compare_scalars(rows, observed, replay, [combined, reference])
        check.trade_limits([combined, reference], *limits.call_args.args[1:])
        extra.update(scalar_sha256=verified["elf_sha256"], scalar_bytes=len(combined))
    lean.check_port(port)
    revision = lean.git(lean.ROOT, "rev-parse", "HEAD") + ("+local" if lean.dirty(lean.ROOT) else "")
    return dict(revision=revision, port=lean.PORT, core=lean.CORE, reference=lean.LEAN_SHA,
                base_sha256=lean.ROOTBIT_SHA, scan_sha256=report["elf_sha256"],
                base_bytes=len(control), scan_bytes=len(candidate), cases=rows,
                unsupported_trades_unscored=3, **extra)


def markdown(data):
    lines = ["### Decode-first scan on the pinned Core subset", "",
             f'ELF size goes from {data["base_bytes"]} to {data["scan_bytes"]} bytes. '
             "Rows compare Rootbit with and without compact_scan on the same histories. "
             "Both versions retain 36 error differences and reject three trades accepted by Lean. "
             "The three trade limits are checked separately without CU scores.", "",
             "| History | Count | Control CU | Scan CU | Unchanged |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for group in ("commit", "rollback", "readonly", "absent"):
        rows = [r for r in data["cases"] if r["group"] == group]
        lines.append(f'| {group} | {len(rows)} | {sum(r["before"] for r in rows)} | '
                     f'{sum(r["after"] for r in rows)} | {sum(r["before"] == r["after"] for r in rows)} |')
    if "scalar_bytes" in data:
        rows = data["cases"]
        lines.extend(["", f'Adding the three scalar options yields {data["scalar_bytes"]} bytes. '
                      f'Total CU across {len(rows)} scored histories goes from '
                      f'{sum(r["after"] for r in rows)} with scan alone to '
                      f'{sum(r["scalar_cu"] for r in rows)}. '
                      f'{sum(r["scalar_cu"] < r["after"] for r in rows)} use fewer CU. '
                      'The rest tie. Known differences are still required.'])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if not sys.flags.isolated or not sys.dont_write_bytecode or not __debug__:
        raise SystemExit("use python -I -B scale/matrix/lean_scan.py with assertions")
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scalars", action="store_true")
    args = parser.parse_args()
    if args.out.resolve().is_relative_to(args.port.resolve()):
        raise SystemExit("keep the output outside the pinned checkout")
    data = measure(args.port.resolve(), scalars=args.scalars)
    args.out.mkdir(exist_ok=True, parents=True)
    (args.out / "lean-scan.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
    (args.out / "lean-scan.md").write_text(markdown(data), encoding="utf8")
