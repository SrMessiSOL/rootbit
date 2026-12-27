"""Separate packed-layout replay of the local contracts for matrix IDs 21 and 41."""
import argparse
import json
from pathlib import Path
from struct import pack

from rb.dispatch import bundle
from scale.matrix.model import Case
from scale.matrix.run import ROOT, digest, inputs, require
from tools.check_bundle import check_bundle


# Header sizes and strides are from the two independent wire oracles.
LAYOUTS = {21: ("transfer.root", 17, 16), 41: ("fees.root", 28, 24)}
OPTIONS = dict(typed_ranges=True, register_alloc=True, decode_first=True)


def fixtures(program, capacity, header, stride):
    # Embed a complete fixture at each end. Retain a byte pattern in all other rows.
    neighbors = (bytes(range(1, 252)) * (capacity * stride // 251 + 1))[:capacity * stride]
    for edge, slot in (("first", 0), ("last", capacity - 1)):
        start = slot * stride

        def embed(state):
            require(len(state) == header + stride, "unexpected matrix state layout")
            return state[:header] + neighbors[:start] + state[header:] + neighbors[start+stride:]

        for c in program.cases:
            yield Case(f"{edge} {c.label}", pack("<BQ", 3, slot) + c.data,
                       embed(c.before), embed(c.after), c.error)

    valid = next(c for c in program.cases if c.error is None)
    initial = valid.before[:header] + neighbors
    for label, slot in (("past last", capacity), ("u64 max", 2**64 - 1)):
        yield Case(label, pack("<BQ", 3, slot) + valid.data, initial, initial, 13)


def measure_one(program, capacity):
    from tests.test_compact_families import execute

    filename, header, stride = LAYOUTS[program.number]
    path = "scale/matrix/packed/" + filename
    text = (ROOT / path).read_text(encoding="utf8")
    template = f"pairs:opaque{2*stride}"
    require(text.count(template) == 1, "unexpected packed layout")
    source = text.replace(template, f"pairs:opaque{capacity*stride}")
    routes = [(3, source)]
    images, stores = [], []
    for enabled in (False, True):
        options = dict(OPTIONS, store_bounds=enabled)
        image = bundle(routes, **options)
        report = check_bundle(routes, image, records=True, fixed_regions=True, **options)
        handler, = report["handlers"]
        sites = handler["sites"]
        require(len(sites) == stride // 8, "incorrect store count")
        for i, (member, site) in enumerate(zip(handler["assignments"], sites, strict=True)):
            require(member["pcs"] == [site["pc"]] and member["capacity"] == capacity
                    and member["offset"] == i*8 and member["origin"] == header
                    and member["stride"] == stride, "incorrect packed member")
            if enabled:
                proof = site.get("proof")
                require(proof and proof["max_offset"] == (capacity-1)*stride + i*8
                        and proof.get("prior_stores", []) == [s["pc"] for s in stores],
                        f"missing or incorrect proof for {member['field']}")
                stores.append(dict(field=member["field"], pc=site["pc"], proof=proof))
            else:
                require(site["guard"] is not None and "proof" not in site, "missing control guard")
        images.append(image)

    require(len({s["proof"]["index_guard"] for s in stores}) == 1,
            "all member stores must reuse the same selection")
    base, candidate = images
    require(len(candidate) < len(base), "expected a smaller packed image")
    cases = []
    for c in fixtures(program, capacity, header, stride):
        (a, before), (b, after) = (execute(image, c.data, c.before) for image in images)
        error = (None if c.error is None else
                 f"TransactionErrorInstructionError((0, Tagged(InstructionErrorCustom({c.error}))))")
        require(a == b and a[:2] == (error, c.after), f"receipt or oracle mismatch in {c.label}")
        require(after <= before and (c.error is not None or after < before),
                f"unexpected compute cost in {c.label}")
        cases.append(dict(label=c.label, custom=c.error, base_cu=before, test_cu=after,
                          fee=a[2], tx_sha256=digest(a[3]), initial_sha256=digest(c.before),
                          state_sha256=digest(a[1])))
    return dict(number=program.number, name=program.name, oracle=program.path,
                path=path, source_sha256=digest(source.encode()), capacity=capacity,
                base_sha256=digest(base), test_sha256=digest(candidate),
                base_bytes=len(base), test_bytes=len(candidate), stores=stores, cases=cases)


def measure():
    require(__debug__, "enable assertions for signed account checks")
    selected = {p.number: p for p in inputs(set(LAYOUTS)) if p.number in LAYOUTS}
    return [measure_one(selected[n], capacity) for n in LAYOUTS for capacity in (2, 4096)]


def summary(rows):
    count = sum(len(r["cases"]) for r in rows)
    lines = ["### Packed variants of local matrix contracts", "",
             f"{count} signed pairs in a separate layout. These keep the original arithmetic "
             "oracles and add a selector and slot. They do not extend upstream ABI coverage.", "",
             "CU sums include each case once. Columns compare store bounds off and on.", "",
             "| Local model | Rows | Proven stores | ELF bytes | Success CU | Rejection CU |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for r in rows:
        values = [f'{r["number"]} {r["name"]}', str(r["capacity"]), str(len(r["stores"])),
                  f'{r["base_bytes"]} → {r["test_bytes"]}']
        for success in (True, False):
            group = [c for c in r["cases"] if (c["custom"] is None) == success]
            values.append(" → ".join(str(sum(c[key] for c in group)) for key in ("base_cu", "test_cu")))
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    rows = measure()
    out.mkdir(exist_ok=True, parents=True)
    (out / "packed.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf8")
    (out / "packed.md").write_text(summary(rows), encoding="utf8")
