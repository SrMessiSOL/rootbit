"""Replay the scalar and combined profiles after field_core.py in integrated-core."""
from collections import defaultdict
import csv
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
import sys


ROOT = Path(os.environ["ROOTBIT_HOME"]).resolve()
PORT = "f751be7944f89d2f388af8ffc865ff0a96c91820"
LEAN = "54c7ebe641d4ea6b3f3f0e343fb0c023d74c83cd"
LEAN_ELF = "02ac408ab31285572d2da7a64c628ac7b5432a99470f1c15376c1e3853fc26bf"
PREVIOUS = "19663c7c762316f0cd155dfe61cb8ad40e38783d2ebf15b99b6c3423daad46c5"
FROZEN = "c597b80531388ffddd3c2c8c858378b80d69b433e74601f490655b57d8e3a0e6"
CURRENT = "b8842af5da9675df525a3380aab39e301c2a354434e3e4bda0d6fb630f099fcc"
FIELD = "e813edca29272d99c02fe42fba936bb981dbe5f04ffe51908a4f18b64fd401d8"
# The linked checker required the reload restored by #104, measured in #103.
SCALAR = "148f1dff5ddcfef9524256210add0a5d23d64c5fed257de30518beb93635e0a5"
UNIFIED = "78f9986fcdd635ee4ba073ac72c7c36e72efd4523f53124315ddf67e8e63ae0a"
TAGS = {0, 2, *range(4, 18), 19, *range(21, 27)}
ROLLBACKS = ["late failure after matcher", "reject dust", "wrong claim slot rolls back resolution"]


def revision(path):
    return subprocess.check_output(["git", "-C", str(path), "rev-parse", "HEAD"], text=True).strip()


def pinned(path, expected):
    image = path.read_bytes()
    if sha256(image).hexdigest() != expected:
        raise ValueError(f"wrong control: {path}")
    return image


def linked(core, routes, options, image):
    # The checker independently decodes the supplied ELF and requires an
    # exact rebuild with the traced compiler before returning its reports.
    report = core.check.check_bundle(routes, image, reads=True, direct_fields=True,
                                      fixed_regions=True, **options)
    handlers = report["handlers"]
    assert sorted(t for h in handlers for t in h["selectors"]) == sorted(t for t, _ in routes)
    assert report["elf_sha256"] == sha256(image).hexdigest()
    core.inventory(handlers)
    for tag, public, stop in ((19, False, 992), (26, True, 544)):
        handler, = (h for h in handlers if h["selectors"] == [tag])
        proof = handler["fixed_close"]
        assert proof["zero_range"] == [40, stop]
        assert proof["public_refund"] == public and proof["recipient_signer"] != public
        assert proof["credit_range"] == [72, 80]
        assert proof["authority_offset"] == (264 if public else 128)
    return report["elf_sha256"]


def comparison(core, reference, candidate, baseline):
    # These harnesses send the very same signed message to three banks.
    # They check errors, CPI, fees, return data and account state, including
    # application rollback on failure. The matcher scaling oracle also
    # constructs the expected positions independently of either compiler.
    suites = (
        core.matcher_cases.check_matcher(reference, candidate, baseline=baseline),
        core.matcher_cases.check_matcher(reference, candidate, bulk=True, baseline=baseline),
        core.matcher_book_cases.check_book(reference, candidate, baseline=baseline),
        core.matcher_scale.compare(candidate, reference, baseline=baseline),
    )
    expected = [(71, 38, 33, 73), (39, 33, 6, 87), (57, 47, 10, 96), (760, 552, 208, 1424)]
    groups = {}
    for label, result, counts in zip(("matcher", "bulk", "books", "v0"), suites, expected, strict=True):
        assert tuple(result[k] for k in ("total", "success", "failed", "cpis")) == counts
        costs = result["costs"]
        assert len(costs) == counts[0] and sum(r[1] for r in costs) == counts[2]
        groups[label] = costs
    history = []
    receipts, covered = core.economic_path(candidate, reference, baseline=baseline, costs=history)
    assert covered == TAGS and len(history) == len(receipts) == 84
    assert [r[0] for r in history if r[1]] == ROLLBACKS
    assert [(r[0], r[3], r[4]) for r in history] == receipts
    groups["continuous"] = history
    return groups


def initialization(core, candidate, baseline, output):
    # InitDex exposes deterministic transaction and state digests. Keep
    # these separate from the matcher and continuous-history denominator.
    before, after = (core.init_dex.measure(image, precedence=True) for image in (baseline, candidate))
    assert len(before) == len(after) == 106 and sum(r["error"] is None for r in after) == 10
    rows = []
    for a, b in zip(before, after, strict=True):
        assert a == dict(b, rootbit_cu=a["rootbit_cu"])
        rows.append(dict(b, prior_cu=a["rootbit_cu"]))
    with (output / "init-dex.json").open("x", encoding="utf8") as out:
        json.dump(rows, out, indent=2)
    return [(r["name"], r["error"] is not None, None, r["rootbit_cu"], r["lean_cu"], r["prior_cu"])
            for r in rows]


def costs(groups, output, name, control):
    buckets = defaultdict(list)
    with (output / "cases.csv").open("x", newline="", encoding="utf8") as out:
        writer = csv.writer(out)
        writer.writerow(("suite", "index", "case", "rejected", "wire_bytes", "wire_scope",
                         f"{name}_cu", "lean_cu", "control_cu", "delta_cu"))
        for suite, rows in groups.items():
            for index, (case, failed, size, new, lean, old) in enumerate(rows):
                assert min(new, lean, old) > 0
                wire = "unreported" if size is None else "fits" if size <= 1232 else "VM only"
                assert wire != "VM only" or suite in ("matcher", "bulk", "books")
                writer.writerow((suite, index, case, failed, size, wire, new, lean, old, new-old))
                buckets[suite, "reject" if failed else "success", wire].append((new, lean, old))
    print(f"\n### {name} versus {control} Core\n")
    print("Suite | Outcome | Wire | Cases | Candidate CU | Lean CU | Control CU | Cheaper | Equal | Higher")
    print("---|---|---|---:|---:|---:|---:|---:|---:|---:")
    increases = 0
    for key, values in sorted(buckets.items()):
        cheaper = sum(a < b for a, _, b in values)
        higher = sum(a > b for a, _, b in values)
        increases += higher
        totals = [sum(col) for col in zip(*values)]
        print(*key, len(values), *totals, cheaper, len(values)-cheaper-higher, higher, sep=" | ")
    total = sum(map(len, groups.values()))
    assert total == 1117
    cheaper = sum(new < old for rows in groups.values() for _, _, _, new, _, old in rows)
    print(f"\n{name} on {total} cases, {cheaper} cheaper, {total-cheaper-increases} equal, {increases} higher.")
    print("Continuous history CU for candidate, Lean and control",
          [sum(row[i] for row in groups["continuous"]) for i in (3, 4, 5)])
    return increases


def main(port, report, previous, expected):
    if not __debug__:
        raise RuntimeError("assertions required by the pinned Core harness")
    port = port.resolve()
    assert revision(ROOT) == expected and revision(port) == PORT
    pinned(previous, PREVIOUS)
    pinned(report / "core.elf", FROZEN)
    baseline = pinned(report / "current-core.elf", CURRENT)
    pinned(report / "field-core.elf", FIELD)
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(port / "lean_core"))
    import integrated as core
    from scale.matrix import field_core

    assert Path(core.__file__).resolve() == port / "lean_core/integrated.py"
    assert Path(sys.modules["rb.dispatch"].__file__).resolve() == ROOT / "rb/dispatch.py"
    assert Path(field_core.__file__).resolve() == ROOT / "scale/matrix/field_core.py"
    assert core.SELECTORS == TAGS and len(TAGS) == 23
    reference = core.check.reference(core.HERE / "fixtures/core-54c7ebe.elf")
    assert sha256(reference).hexdigest() == LEAN_ELF
    routes, options = core.plan()
    assert {t for t, _ in routes} == TAGS
    assert options["register_alloc"] and options["typed_ranges"] and not options.get("outline")
    assert not options.get("field_ranges") and not options.get("scalar_cleanup")
    options.update(field_ranges=False, scalar_cleanup=False)
    assert linked(core, routes, options, baseline) == CURRENT
    recipe = dict(field_ranges=False, scalar_cleanup=False)
    control = "current"
    for name, changes in (
        ("scalar", dict(scalar_cleanup=True)),
        ("unified", dict(field_ranges=True, word_quotients=True, compact_words=True, frame_registers=True)),
        ("reuse", dict(source_reuse=True)),
    ):
        print(f"\nBuilding {name} against {control} with {changes}", flush=True)
        candidate_options = dict(options, **changes)
        image = core.check.bundle(routes, **candidate_options)
        digest = linked(core, routes, candidate_options, image)
        if name == "scalar":
            assert digest == SCALAR, digest
        if name == "unified":
            assert digest == UNIFIED, digest
        output = report / f"{name}-core"
        output.mkdir()
        info = dict(compiler=expected, port=PORT, lean_source=LEAN, python=platform.python_version(),
                    solders=version("solders"), z3=version("z3-solver"), lean=LEAN_ELF,
                    previous=PREVIOUS, frozen=FROZEN, field=FIELD, control=sha256(baseline).hexdigest(),
                    candidate=digest, control_bytes=len(baseline), candidate_bytes=len(image),
                    same_elf=image == baseline, control_recipe=dict(plan="integrated.plan()", overrides=recipe),
                    candidate_changes=changes,
                    routes=[dict(selector=t, source_sha256=sha256(s.encode()).hexdigest()) for t, s in routes])
        with (output / "inputs.json").open("x", encoding="utf8") as out:
            json.dump(info, out, indent=2)
        with (output / "candidate.elf").open("xb") as out:
            out.write(image)
        print("Control and candidate ELF bytes", len(baseline), len(image), "SHA-256", digest, flush=True)
        # These overlap other suites and are not extra scored observations.
        field_core.economic_regressions(core, image, reference, digest)
        groups = comparison(core, reference, image, baseline)
        groups["init"] = initialization(core, image, baseline, output)
        increases = costs(groups, output, name, control)
        print("\nAll 23 selectors succeeded in the continuous history. Rollbacks:", ", ".join(ROLLBACKS))
        if increases or len(image) > len(baseline):
            raise ValueError(f"{name} regressed on {increases} cases, byte delta {len(image)-len(baseline)}")
        baseline, options, control = image, candidate_options, name
        recipe.update(changes)


if __name__ == "__main__":
    port, report, previous, expected = sys.argv[1:]
    main(Path(port), Path(report), Path(previous), expected)
