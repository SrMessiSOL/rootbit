"""Measure the optional scan and scalar profiles on the pinned Core replay.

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


def initial_digest(slot, calls, initial, pid, payer, pfl):
    """Bind supplied accounts, including absent records, and the ordered call ABI."""
    accounts = sorted((str(key), None if record is None else sha256(bytes(record)).hexdigest())
                      for key, record in initial.items())
    instructions = [(call.data.hex(), [(str(k), k in call.signed, k in call.writable)
                                       for k in call.keys]) for call in calls]
    inputs = [slot, str(pid), str(payer), str(pfl), accounts, instructions]
    return sha256(json.dumps(inputs, separators=(",", ":")).encode()).hexdigest()


def signed_replay(check, replay, *args, **kwargs):
    # Observe the real signed bytes without reconstructing the transaction
    # or changing the VM. The pin signs exactly once for both images.
    transaction = check.Transaction
    digests = []

    class Capture:
        @staticmethod
        def new_signed_with_payer(*values, **options):
            tx = transaction.new_signed_with_payer(*values, **options)
            digests.append(sha256(bytes(tx)).hexdigest())
            return tx

    _, calls, _, initial, pid, _, payer, pfl, _ = args
    start = initial_digest(check.SLOT, calls, initial, pid, payer, pfl)
    with patch.object(check, "Transaction", Capture):
        costs = replay(*args, **kwargs)
    digest, = digests
    if any(type(value) is not int or value <= 0 for value in costs):
        raise ValueError("invalid signed replay cost")
    return costs, dict(initial_sha256=start, tx_sha256=digest)


def compare_scalars(rows, observed, replay, images, *, field="scalar_cu", prior="after"):
    for row, (args, kwargs, (_, lean_cu), fixture) in zip(rows, observed, strict=True):
        (cost, repeated), actual = replay(*args[:-1], images, **kwargs)
        if actual != fixture:
            raise ValueError((row["label"], "changed scalar fixture"))
        if repeated != lean_cu or cost > row[prior]:
            raise ValueError((row["label"], "unexpected scalar cost", row[prior], cost, lean_cu, repeated))
        row[field] = cost


def compare_ownership(rows, observed, replay, images):
    """Demand exact agreement on absent accounts and keep the 14 CPI differences visible."""
    for row, (args, kwargs, (_, lean_cu), fixture) in zip(rows, observed, strict=True):
        # The control already checked the exact Lean status for this transaction.
        # Without gap the pinned checker requires the same error AND post-state.
        options = {} if kwargs.get("gap") == "absent" else kwargs
        (cost, repeated), actual = replay(*args[:-1], images, **options)
        if actual != fixture or repeated != lean_cu:
            raise ValueError((row["label"], "changed owner-order fixture or reference"))
        row["owner_cu"] = cost
    matched = [row for row in rows if row["group"] != "readonly"]
    return dict(exact=len(matched), readonly=len(rows)-len(matched),
                higher=sum(r["owner_cu"] > r["scalar_cu"] for r in rows),
                delta=sum(r["owner_cu"] - r["scalar_cu"] for r in rows))


def bind_groups(rows, control):
    """Cross-check both control cost columns against the complete pinned transcript."""
    if Counter(r["group"] for r in rows) != dict(commit=386, rollback=444, readonly=14, absent=22):
        raise ValueError("incomplete signed replay")
    offset = 0
    for ok, failed in zip(control["accepted"][:-1], control["rejected"][:-1], strict=True):
        end = offset + ok["cases"] + failed["cases"]
        cohort = rows[offset:end]
        for group, expected in (("commit", ok), ("rollback", failed)):
            part = [r for r in cohort if r["group"] == group]
            if (len(part) != expected["cases"]
                    or sum(r["before"] for r in part) != expected["rootbit_cu"]
                    or sum(r["lean_cu"] for r in part) != expected["lean_cu"]
                    or sum(r["before"] < r["lean_cu"] for r in part) != expected["rootbit_lower"]):
                raise ValueError(("changed control group", expected["workload"], group))
            for row in part:
                row["workload"] = expected["workload"]
        offset = end
    for row in rows:
        row["strict"] = row["group"] in ("commit", "rollback")
        if row["strict"] != ("workload" in row) or (row["failure"] is None) != (row["group"] == "commit"):
            raise ValueError("inconsistent signed outcome")
        if not row["strict"]:
            row["workload"] = None


def strict_comparison(rows):
    result = {}
    for group in ("commit", "rollback"):
        cohort = [r for r in rows if r["strict"] and r["group"] == group]
        deltas = [r["scalar_cu"] - r["lean_cu"] for r in cohort]
        result[group] = dict(cases=len(cohort), rootbit_cu=sum(r["scalar_cu"] for r in cohort),
                             lean_cu=sum(r["lean_cu"] for r in cohort),
                             rootbit_lower=sum(d < 0 for d in deltas), equal=deltas.count(0),
                             rootbit_higher=sum(d > 0 for d in deltas))
    return result


def workload_costs(rows):
    """Keep local losses visible even when another operation saves more CU."""
    exact = [r for r in rows if r["strict"]]
    result = []
    for name in dict.fromkeys(r["workload"] for r in exact):
        group = [r for r in exact if r["workload"] == name]
        deltas = [r["scalar_cu"] - r["lean_cu"] for r in group]
        result.append(dict(workload=name, cases=len(group),
                           successes=sum(r["group"] == "commit" for r in group),
                           rootbit_cu=sum(r["scalar_cu"] for r in group),
                           lean_cu=sum(r["lean_cu"] for r in group),
                           higher=sum(d > 0 for d in deltas),
                           excess=sum(d for d in deltas if d > 0),
                           worst=max([0, *deltas])))
    return result


def measure(port, *, scalars=False):
    from scale.matrix import lean
    from tools.profile_elf import profile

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
    original_replay = check.replay

    def replay(*args, **kwargs):
        return signed_replay(check, original_replay, *args, **kwargs)

    def record(*args, **kwargs):
        costs, fixture = replay(*args, **kwargs)
        observed.append((args, kwargs, costs, fixture))
        return costs

    # Public, deterministic LiteSVM fixtures only. Keep the normal standalone
    # checker on fresh wallets. Never include any signing material in output.
    keypair = check.Keypair
    seeds = iter(range(6))

    def test_wallet():
        seed = sha256(f"rootbit/lean-core/matrix/{next(seeds)}".encode()).digest()
        return keypair.from_seed(seed)

    argv = ["check.py", "--lean-elf", str(core / "fixtures/core-54c7ebe.elf")]
    with (redirect_stdout(transcript), patch.object(sys, "argv", argv),
          patch.object(check, "Keypair", test_wallet if scalars else keypair),
          patch.object(check, "bundle", wraps=check.bundle) as link,
          patch.object(check, "trade_limits", wraps=check.trade_limits) as limits,
          patch.object(check, "replay", record)):
        check.main()
    control_report = lean.report(transcript.getvalue())
    link.assert_called_once()
    limits.assert_called_once()
    routes, = link.call_args.args
    options = dict(link.call_args.kwargs, compact_scan=True)
    candidate = check.bundle(routes, **options)
    report = check.check_bundle(routes, candidate, reads=True, **options)
    control, reference = limits.call_args.args[0]
    if (sha256(control).hexdigest() != lean.ROOTBIT_SHA
            or sha256(candidate).hexdigest() != report["elf_sha256"]
            or sha256(reference).hexdigest() != lean.LEAN_SHA or len(candidate) >= len(control)):
        raise ValueError("unexpected control or candidate size")
    check_handlers(control, candidate, report)
    images = [candidate, reference]
    rows = []
    for args, kwargs, (before, lean_cu), fixture in observed:
        name, calls, failure, initial, _, _, _, pfl, original = args
        if original != [control, reference]:
            raise ValueError("unexpected replay images")
        (after, repeated), actual = replay(*args[:-1], images, **kwargs)
        if actual != fixture:
            raise ValueError((name, "changed scan fixture"))
        create = pfl in initial and initial[pfl] is None
        records = full_records(calls, failure, create)
        if repeated != lean_cu or before - after != 2 * records:
            raise ValueError((name, "unexpected cost", before, after, records, lean_cu, repeated))
        rows.append(dict(label=name, group=kwargs.get("gap") or ("commit" if failure is None else "rollback"),
                         failure=failure, tags=[call.data[0] if call.data else None for call in calls],
                         system_create=create, full_records=records, before=before, after=after,
                         lean_cu=lean_cu, **fixture))
    bind_groups(rows, control_report)
    # The three unsupported trades have an independent state and error
    # oracle but no per-transaction CU return value. Keep them unscored.
    check.trade_limits(images, *limits.call_args.args[1:])
    extra = {}
    if scalars:
        from scale.matrix import lean_excess, lean_positions
        scalar = dict(options, compact_predicates=True, signed_word=True, reuse_literals=True)
        prior = check.bundle(routes, **scalar)
        baseline = check.check_bundle(routes, prior, reads=True, **scalar)
        if inventory(report) != inventory(baseline) or sha256(prior).hexdigest() != baseline["elf_sha256"]:
            raise ValueError("unexpected scalar control")
        compare_scalars(rows, observed, replay, [prior, reference], field="prior_cu")
        check.trade_limits([prior, reference], *limits.call_args.args[1:])
        flags = dict(scalar, word_proofs=True)
        combined = check.bundle(routes, **flags)
        verified = check.check_bundle(routes, combined, reads=True, **flags)
        if (inventory(report) != inventory(verified) or len(combined) > len(prior) or len(prior) >= len(candidate)
                or sha256(combined).hexdigest() != verified["elf_sha256"]):
            raise ValueError("unexpected scalar inventory or size")
        compare_scalars(rows, observed, replay, [combined, reference], prior="prior_cu")
        check.trade_limits([combined, reference], *limits.call_args.args[1:])
        extra.update(prior_sha256=baseline["elf_sha256"], prior_bytes=len(prior),
                     scalar_sha256=verified["elf_sha256"], scalar_bytes=len(combined),
                     scalar_profile=profile(combined), strict_comparison=strict_comparison(rows))
        extra["workloads"] = workload_costs(rows)
        extra["excess_by_history"] = lean_excess.breakdown(rows)
        extra["withdrawals"] = lean_positions.measure(observed, replay, control, prior, combined, reference)
        priority = dict(flags, owner_before_size=True)
        alternate = check.bundle(routes, **priority)
        audit = check.check_bundle(routes, alternate, reads=True, **priority)
        if inventory(audit) != inventory(verified) or sha256(alternate).hexdigest() != audit["elf_sha256"]:
            raise ValueError("unexpected owner-order verification")
        images = [alternate, reference]
        extra["ownership"] = dict(compare_ownership(rows, observed, replay, images),
                                  size=len(alternate), sha256=audit["elf_sha256"])
        check.trade_limits(images, *limits.call_args.args[1:])
        # Link the additional route without changing the frozen fixture or its ranking.
        from scale.matrix import lean_close
        extended, linked = lean_close.build(routes, priority)
        original = [h for h in linked["handlers"] if h["selectors"] != [19]]
        if inventory(dict(handlers=original)) != inventory(audit):
            raise ValueError("different memory inventory after linking close")
        extended_rows = [r.copy() for r in rows]
        compare_ownership(extended_rows, observed, replay, [extended, reference])
        check.trade_limits([extended, reference], *limits.call_args.args[1:])
        added = lean_close.histories(extended, reference)
        extra["with_close"] = dict(sha256=linked["elf_sha256"], size=len(extended),
                                  effect=next(h["fixed_close"] for h in linked["handlers"]
                                              if h["selectors"] == [19]),
                                  cases=added, original_cu=[r["owner_cu"] for r in extended_rows])
        from scale.matrix import lean_profiles
        extra["linked_profiles"] = lean_profiles.measure(
            check, routes, priority, audit, rows, observed, replay, reference,
            limits.call_args.args[1:], inventory, compare_ownership)
    lean.check_port(port)
    revision = lean.git(lean.ROOT, "rev-parse", "HEAD") + ("+local" if lean.dirty(lean.ROOT) else "")
    return dict(revision=revision, port=lean.PORT, core=lean.CORE, reference=lean.LEAN_SHA,
                control_report=control_report, reference_bytes=len(reference),
                base_sha256=lean.ROOTBIT_SHA, scan_sha256=report["elf_sha256"], base_profile=profile(control),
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
        lines.extend(["", f'Adding scalar options and word proofs yields {data["scalar_bytes"]} bytes. '
                      f'Total Rootbit CU across {len(rows)} measured histories goes from '
                      f'{sum(r["after"] for r in rows)} with scan alone to '
                      f'{sum(r["scalar_cu"] for r in rows)}. '
                      f'{sum(r["scalar_cu"] < r["after"] for r in rows)} use fewer CU. '
                      'The rest tie. This diagnostic includes the 36 different errors.', "",
                      "### Optimized Rootbit against the pinned Lean Core ELF", "",
                      "Both images receive identical signed transactions and starting accounts. "
                      "The matrix uses reproducible public test wallets in isolated LiteSVM banks. "
                      "Only exact matches enter this comparison. The 36 different errors and "
                      "three unsupported trades remain outside both cost rows.", "",
                      "| History | Cases | Rootbit CU | Lean CU | Rootbit lower | Equal | Rootbit higher |",
                      "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for group, title in (("commit", "Success"), ("rollback", "Matched rejection")):
            lines.append((f"| {title} | " + "{cases} | {rootbit_cu} | {lean_cu} | {rootbit_lower} | "
                          "{equal} | {rootbit_higher} |").format(**data["strict_comparison"][group]))
        lines.extend(["", "These ELFs provide different functionality. Only the tested subset is comparable.",
                      f'- Optimized Rootbit, {data["scalar_bytes"]} bytes, SHA-256 {data["scalar_sha256"]}',
                      f'- Lean Core, {data["reference_bytes"]} bytes, SHA-256 {data["reference"]}'])
    if "prior_bytes" in data:
        gains = [r["prior_cu"] - r["scalar_cu"] for r in rows if r["strict"]]
        lines.extend(["", "### Isolated word proofs", "",
                      f'Changing only word_proofs reduces the image from {data["prior_bytes"]} '
                      f'to {data["scalar_bytes"]} bytes and saves {sum(gains)} CU across '
                      f'{len(gains)} matched cases. {sum(g > 0 for g in gains)} improve. '
                      'The rest tie. Every measured case is checked against both Rootbit profiles.'])
    if "ownership" in data:
        alt = data["ownership"]
        lines.extend(["", "### Separate owner-first diagnostic", "",
                      f'{alt["exact"]} exact matches including the 22 absent records. '
                      f'{alt["readonly"]} read-only CPI differences remain. '
                      'Three unsupported trades are separate. The scored profile is unchanged.',
                      f'With owner_before_size the ELF is {alt["size"]} bytes '
                      f'({alt["size"] - data["scalar_bytes"]:+d}). '
                      f'{alt["higher"]} histories cost more. Aggregate change across all '
                      f'{len(rows)} measured histories including different errors is {alt["delta"]:+d} CU.',
                      f'SHA-256 {alt["sha256"]}'])
    if "with_close" in data:
        ext = data["with_close"]
        costs = [a-r["owner_cu"] for a, r in zip(ext["original_cu"], rows, strict=True)]
        direct, = [r for r in ext["cases"] if r["case"] == "close"]
        lines.extend(["", "### Additional linked candidate with selector 19", "",
                      f'{ext["size"]} bytes. All original histories retain the owner-first outcomes. '
                      f'{sum(x > 0 for x in costs)} calls cost more due to the extra route. '
                      f'Total CU change on those 866 inputs is {sum(costs):+d}.',
                      f'The same image matches all {len(ext["cases"])} close cases. Direct close '
                      f'costs {direct["rootbit_cu"]} vs {direct["lean_cu"]} CU. '
                      'These cases stay outside the pinned workload.',
                      f'SHA-256 {ext["sha256"]}'])
    if "linked_profiles" in data:
        from scale.matrix import lean_profiles
        lines.extend(["", *lean_profiles.markdown(data["linked_profiles"])])
    if "workloads" in data:
        lines.extend(["", "### Which operations still cost more?", "",
                      "Each group includes matching successes and rejections. Excess sums only "
                      "the positive CU differences against Lean, before any savings elsewhere.", "",
                      "| Group | Cases | Rootbit CU | Lean CU | Rootbit higher | Excess CU | Worst excess CU |",
                      "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for row in data["workloads"]:
            lines.append(("| {workload} | {cases} | {rootbit_cu} | {lean_cu} | "
                          "{higher} | {excess} | {worst} |").format(**row))
    if "excess_by_history" in data:
        from scale.matrix import lean_excess
        lines.extend(["", *lean_excess.markdown(data["excess_by_history"])])
    if "withdrawals" in data:
        from scale.matrix import lean_positions
        lines.extend(["", *lean_positions.markdown(data["withdrawals"])])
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
