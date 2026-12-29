"""Replay the checked fixed-record profiles against the pinned Pinocchio programs."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from struct import unpack_from
import subprocess
import sys
from tempfile import TemporaryDirectory

from rb.checks.check_bundle import check_bundle
from rb.dispatch import bundle
from tests.test_fixed_record_vm import routes
from . import peer
from .cases import replay

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OPTIONS = dict(typed_ranges=True, register_alloc=True, decode_first=True, store_bounds=True,
               compact_math=True, compact_scan=True, compact_predicates=True, field_ranges=True,
               private_spills=True)
CONTROL_RECEIPTS = "7002b82c2c065d7817b79b04e793a00e07264a407c1eba6bccd987938ba1c52e"


def digest(data):
    return sha256(data).hexdigest()


def executable_bytes(image):
    pos, = unpack_from("<Q", image, 32)
    width, num = unpack_from("<HH", image, 54)
    total = 0
    for i in range(num):
        kind, flags, offset, _, _, size = unpack_from("<IIQQQQ", image, pos + i*width)
        if kind == 1 and flags & 1:
            assert offset + size <= len(image) and size % 8 == 0
            total += size
    assert total
    return total


def measure(folder, n, policy, pins):
    programs = routes(n)
    if policy == 2:
        programs = [(tag, src.replace("require delta != 17 else 81",
                                      "require delta != 17 else 81\nrequire delta != 18 else 81")
                             .replace("require mark != 0 else 82", "require mark > 1 else 82"))
                    for tag, src in programs]
    images, profiles = {}, {}
    for level in peer.PROFILES:
        name = "rust-" + level
        images[name] = (folder/f"rust-{n}-{policy}-{level}.so").read_bytes()
        profiles[name] = dict(source_sha256=digest(peer.source(n, policy, level)),
                              opt_level="z" if level == "z" else "3", limit_accounts=level == "limit2")
    for name in ("rb-compact", "rb-byte"):
        options = dict(OPTIONS, byte_stores=name == "rb-byte")
        image = images[name] = bundle(programs, **options)
        proof = check_bundle(programs, image, records=True, fixed_regions=True, **options)
        assert digest(image) == proof["elf_sha256"] and bundle(programs, **options) == image
        assignments = {}
        for handler in proof["handlers"]:
            tag, = handler["selectors"]
            member, = handler["assignments"]
            if tag == 7:
                assert (member["read_pc"] is None) == options["byte_stores"]
                assert member["window"] == (16 if options["byte_stores"] else 9)
            assignments[tag] = (member["account"], member["field"], member["offset"],
                                member["stride"], member["capacity"])
        assert assignments == {3: ("fleet", "distance", 8, 16, n), 7: ("station", "state", 16, 17, n)}
        profiles[name] = dict(options=options, checks=proof,
                              sources={tag: digest(src.encode()) for tag, src in programs})
    assert set(pins) == set(images) - {"rb-byte"}
    for name, image in images.items():
        if name in pins and digest(image) != pins[name]:
            raise ValueError(f"Unexpected ELF for {name}, capacity {n}, policy {policy}")
        profiles[name].update(elf_sha256=digest(image), elf_bytes=len(image),
                              executable_load_bytes=executable_bytes(image))
    rows = list(replay(images, n, policy))
    assert len(rows) == 36
    return dict(profiles=profiles, cases=rows)


def summarize(rows):
    costs = {k: sum(r["cu"][k] for r in rows) for k in rows[0]["cu"]}
    paired = {}
    for other in costs.keys() - {"rb-byte"}:
        deltas = [r["cu"]["rb-byte"] - r["cu"][other] for r in rows]
        paired[other] = dict(lower=sum(d < 0 for d in deltas), equal=deltas.count(0),
                             higher=sum(d > 0 for d in deltas), worst=max(deltas))
    return dict(count=len(rows), cu=costs, candidate_vs=paired)


def run(folder, tools):
    pins = json.loads((HERE/"pins.json").read_bytes())
    builds = {}
    for n in (2, 4096):
        for policy in (1, 2):
            key = f"{n}-v{policy}"
            builds[key] = measure(folder, n, policy, pins[key])
        # The same wire messages must expose the four policy changes.
        before, after = [builds[f"{n}-v{p}"]["cases"] for p in (1, 2)]
        assert all(a["tx"] == b["tx"] for a, b in zip(before, after, strict=True))
        changed = [a["name"] for a, b in zip(before, after)
                   if (a["error"], a["state"]) != (b["error"], b["state"])]
        assert changed == ["3-changed", "7-changed", "undo-new-3", "undo-new-7"]
    rows = [r for group in builds.values() for r in group["cases"]]
    # Freeze signed inputs, outcomes and every cost except the new candidate.
    controls = [dict(r, cu={k: c for k, c in r["cu"].items() if k != "rb-byte"}) for r in rows]
    receipts = digest(json.dumps(controls, sort_keys=True, separators=(",", ":")).encode())
    if receipts != CONTROL_RECEIPTS:
        raise ValueError("Reference replay differs from the original 144 observations")
    totals = dict(all=summarize(rows), accepted=summarize([r for r in rows if r["error"] is None]),
                  rejected=summarize([r for r in rows if r["error"] is not None]))
    return dict(control_receipts_sha256=receipts, python=sys.version.split()[0], tools=tools,
                target=peer.TARGET, rustflags=peer.FLAGS, lock_sha256=digest((peer.HERE/"Cargo.lock").read_bytes()),
                dependencies={p: version(p) for p in ("solders", "z3-solver")},
                unique_messages=len({r["tx"] for r in rows}), versions=builds, totals=totals)


def identity():
    def git(*args):
        return subprocess.check_output(["git", "-C", ROOT, *args], text=True).strip()
    return dict(revision=git("rev-parse", "HEAD"), compiler_tree=git("rev-parse", "HEAD:rb"),
                local_edits=git("status", "--porcelain"))


def main():
    if not __debug__:
        raise RuntimeError("Enable assertions for independent account and error checks")
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--tools", type=Path)
    mode.add_argument("--images", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists() or args.out.resolve().is_relative_to(ROOT):
        parser.error("Use a new output file outside the checkout")
    before = identity()
    if args.images:
        result = run(args.images, "pinned ELF replay")
    else:
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            result = run(folder, peer.build(args.tools.resolve(), folder))
    if before != identity():
        raise RuntimeError("The checkout changed during replay")
    result.update(before)
    with args.out.open("x", encoding="utf8") as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write("\n")
    print(json.dumps(result["totals"], indent=2, sort_keys=True))
    if result["totals"]["all"]["candidate_vs"]["rb-compact"]["higher"]:
        raise SystemExit("CU regression against compact Rootbit, see per-case results")


if __name__ == "__main__":
    main()
