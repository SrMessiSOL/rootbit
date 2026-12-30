"""Measure prefix, word and compact word builds on the same signed reserve inputs.

Compaction must shrink each #110 ELF while preserving all effects and never
increasing CU on an individual transaction. Compare static slots separately
from executed instructions and direct frame operations.
"""
from collections import Counter
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sys

from scale.matrix import lending as ledger


ROOT = Path(__file__).resolve().parents[2]
PROFILER = ROOT.parent / "profiler/scale/matrix/division_profile.py"
PINS = {
    "bounded": "b55308773c910ad53c9b1bf8c4ffd842cc4050463bbaddfad5b3c89c1c828b06",
    "bounded_prefix": "86f35ae94f4c8c15f6ba3a9448545fcce0808a9e3262968667d5b4c121f4955e",
    "rust": "6834422210a3d771f347a5f3bcf1d1554de75c7aea7a346f8b158d14acade44a",
}
# Signed #110 head, run 52809134289. Only compact_words may vary from these builds.
WORD_PINS = {
    "scalar_word": ("0659af00e04535a0955df77173d7b4363e0f42df5f14343e434f31f62d320d4e", 155784),
    "bounded_word": ("41c33e4d75d7e6a4789f263c5ec8e51ebb0f94e752d6500a81e4940f0bab5458", 152496),
}


def digest(raw):
    return sha256(raw).hexdigest()


def replay(image, histories, rows):
    results = (r for h in histories for r in ledger.replay(h, image))
    costs = []
    for row, (receipt, cost) in zip(rows, results, strict=True):
        assert receipt == {k: v for k, v in row.items() if k != "cu"}, receipt
        costs.append(cost)
    return costs


def instruction_counts(image):
    # Image.code contains just the first slot of each double-word immediate.
    ops = Counter(op for op, _, _, _ in image.code.values())
    lddw = ops[0x18]
    slots = len(image.code) + lddw
    assert slots * 8 == len(image.text) == len(image.raw) - image.offset
    return dict(slots=slots, text_bytes=len(image.text), non_text_bytes=image.offset,
                instructions=len(image.code), lddw=lddw, mov32=ops[0xbc],
                lsh64=ops[0x67]+ops[0x6f], rsh64=ops[0x77]+ops[0x7f],
                mul64=ops[0x27]+ops[0x2f], div64=ops[0x37]+ops[0x3f],
                mod64=ops[0x97]+ops[0x9f])


def frame_counts(image, histories, rows, name):
    """Count executed direct r10 accesses over the entire image, including setup."""
    base = [r["cu"][name] for r in rows]
    probes = []

    def probe(tag, pcs, copies=1):
        binary = image.insert(pcs, copies)
        costs = replay(binary, histories, rows)
        hits = [a-b for a, b in zip(costs, base, strict=True)]
        assert min(hits) >= 0
        probes.append(dict(tag=tag, pcs=pcs, copies=copies, sha256=digest(binary), hits=hits))
        return hits

    calls = [r["instructions"] if r["failed_at"] is None else r["failed_at"]+1 for r in rows]
    assert probe("entry", [image.entry]) == calls
    assert probe("double", [image.entry], 2) == [2*n for n in calls]
    groups = {"loads": [], "stores": [], "other": []}
    for pc, (op, regs, _, _) in image.code.items():
        if op in (0x79, 0x71, 0x69, 0x61) and regs >> 4 == 10:
            groups["loads"].append(pc)
        elif op in (0x7b, 0x73, 0x6b, 0x63) and regs & 15 == 10:
            groups["stores"].append(pc)
        else:
            groups["other"].append(pc)
    counts = {}
    for kind, pcs in groups.items():
        # Disjoint shards keep the signed transaction budgets unchanged.
        totals = [0] * len(rows)
        for i in range(min(4, len(pcs))):
            hits = probe(f"{kind}-{i}", pcs[i::4])
            totals = [a+b for a, b in zip(totals, hits, strict=True)]
        counts[kind] = totals
    assert [sum(v) for v in zip(*counts.values(), strict=True)] == base
    loads, stores = sum(counts["loads"]), sum(counts["stores"])
    print(name, "direct frame loads", loads, "stores", stores, "total", loads+stores)
    return dict(loads=loads, stores=stores, total=loads+stores, per_case=counts, probes=probes)


def main(out):
    if not __debug__:
        raise RuntimeError("enable assertions for the signed ledger replay")
    # Only load the probe helper from the pinned external checkout. Keep the
    # compiler, the ledger model and the transaction generator on this branch.
    spec = spec_from_file_location("probe_helper", PROFILER)
    helper = module_from_spec(spec)
    spec.loader.exec_module(helper)
    assert Path(ledger.__file__).resolve().is_relative_to(ROOT)
    assert Path(ledger.bundle.__code__.co_filename).resolve().is_relative_to(ROOT)
    data = json.loads((out / "prefix-ledger.json").read_text())
    rows, builds = data["cases"], data["builds"]
    assert len(rows) == 48 and sum(r["error"] is None for r in rows) == 19
    assert [sum(r["cu"][k] for r in rows) for k in PINS] == [3991975, 1613161, 332220]
    source = Path(ledger.__file__).with_suffix(".root").read_bytes()
    assert digest(source) == data["rootbit_source"] == "1046f0991019e58388e28ef900d1042b7f9810f51127cc8cb74cd73d3e2b0739"
    routes = [(0, source.decode())]
    histories = list(ledger.histories(data["max_batch"]))
    data.update(word_revision=os.environ["HARNESS"], profiler_sha256=digest(PROFILER.read_bytes()),
                word_control="1636ef6e895cbd8ba410f57fdff802d09911a91d")
    images = {}
    for name in ("scalar", "bounded", "scalar_prefix", "bounded_prefix", "rust"):
        item = builds[name]
        raw = (out / ("reserve.so" if name == "rust" else name + ".so")).read_bytes()
        assert digest(raw) == item["sha256"] == PINS.get(name, item["sha256"])
        assert len(raw) == item["elf_bytes"]
        if name != "rust":
            assert ledger.bundle(routes, **item["options"]) == raw
        assert replay(raw, histories, rows) == [r["cu"][name] for r in rows]
        images[name] = raw
    for name in ("scalar_word", "bounded_word", "scalar_compact", "bounded_compact"):
        profile, variant = name.split("_")
        if variant == "word":
            options = dict(builds[profile + "_prefix"]["options"])
            assert options.pop("skip_quotient_zeros") is True and options == builds[profile]["options"]
            options["word_quotients"] = True
        else:
            options = dict(builds[profile + "_word"]["options"], compact_words=True)
        raw = ledger.bundle(routes, **options)
        assert raw == ledger.bundle(routes, **options)
        proof = ledger.check_bundle(routes, raw, records=True, reads=True, **options)
        assert proof["elf_sha256"] == digest(raw)
        handler, = proof["handlers"]
        assert [(a["field"], a["offset"], a["stride"]) for a in handler["assignments"]] == [
            ("cash", 0, 24), ("shares", 8, 24)]
        assert [(a["account"], a["kind"], a["width"]) for a in handler["scalar_reads"]] == [
            ("book", "guarded", 8)] * 2
        for row, cu in zip(rows, replay(raw, histories, rows), strict=True):
            row["cu"][name] = cu
        if variant == "word":
            assert (digest(raw), sum(r["cu"][name] for r in rows)) == WORD_PINS[name], name
        images[name] = raw
        builds[name] = dict(elf_bytes=len(raw), sha256=digest(raw), options=options)
        (out / (name + ".so")).write_bytes(raw)

    print("\n| Profile | ELF bytes | Success CU | Reject CU | Total CU | Without 22-call batches | Against | Lower / equal / higher |")
    print("|---|---:|---:|---:|---:|---:|---|---:|")
    data["word_comparisons"] = []
    for name in images:
        profile = name.split("_")[0]
        ref = profile + "_prefix" if name.endswith("_word") else profile
        if name.endswith("_compact"):
            ref = profile + "_word"
        if name == "rust":
            ref = "bounded_word"
        delta = [r["cu"][name] - r["cu"][ref] for r in rows]
        lower, higher = sum(d < 0 for d in delta), [i for i, d in enumerate(delta) if d > 0]
        ok, bad = (sum(r["cu"][name] for r in rows if (r["error"] is None) == flag) for flag in (True, False))
        small = sum(r["cu"][name] for r in rows if r["instructions"] != 22)
        size = len(images[name])
        data["word_comparisons"].append(dict(profile=name, ref=ref, delta_bytes=size-len(images[ref]),
            delta_cu=delta, higher_indices=higher, lower=lower, equal=delta.count(0),
            success_cu=ok, reject_cu=bad, total_cu=ok+bad, without_batches=small))
        print(f"| {name} | {size} | {ok} | {bad} | {ok+bad} | {small} | {ref} | {lower} / {delta.count(0)} / {len(higher)} |")
    print()
    for name in images:
        print(name, builds[name]["sha256"])
    decoded = {name: helper.Image(raw) for name, raw in images.items()
               if name.endswith(("_word", "_compact")) or name == "bounded_prefix"}
    data["static"] = {name: instruction_counts(image) for name, image in decoded.items()}
    for name, counts in data["static"].items():
        print(name, "static", counts)
    data["frame"] = {name: frame_counts(decoded[name], histories, rows, name)
                     for name in ("bounded_prefix", "bounded_word", "bounded_compact")}
    (out / "word-ledger.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
    for profile in ("scalar", "bounded"):
        assert all(row["cu"][profile+"_word"] <= row["cu"][profile+"_prefix"] for row in rows)
        base, compact = profile + "_word", profile + "_compact"
        assert len(images[compact]) < len(images[base]), compact
        for row in rows:
            assert row["cu"][compact] <= row["cu"][base], (compact, row["label"], row["step"])
    assert sum(row["cu"]["bounded_word"] for row in rows) < sum(row["cu"]["rust"] for row in rows)
    assert data["frame"]["bounded_word"]["total"] < data["frame"]["bounded_prefix"]["total"]


if __name__ == "__main__":
    main(Path(sys.argv[1]))
