"""Compare the linked CLI, stdio MCP and benchmark artifact before any VM replay."""
import argparse
import asyncio
from base64 import b64decode
import json
from struct import iter_unpack
from pathlib import Path
import subprocess
import sys
import traceback
from tempfile import TemporaryDirectory

from mcp import Client, StdioServerParameters

from rb.build_profile import NAME, DISPATCH, SCAN_DISPATCH, WIDTH_DISPATCH, ARITY_DISPATCH, digest
from rb.dispatch import bundle
from tools.custody.dispatch_proof import inspect, prove_dispatch
from tools.custody.machine import certify_machine
from tools.custody.kit import run_kit
from tools.custody.proofs import prove
from tools.custody.replay import run

ROOT = Path(__file__).resolve().parents[2]
CLI = [sys.executable, "-B", str(ROOT / "rootbit.py")]
PROGRAMS = ("escrow", "vault", "vesting")


def compiled(name, out, reference, prior):
    base = ROOT / "examples" / "custody" / name
    paths = {int(p.stem.split("_")[0]): p for p in sorted(base.glob("*.root"))}
    sources = {tag: path.read_bytes().decode() for tag, path in paths.items()}
    assert set(sources) == ({0, 1, 2, 3} if name == "escrow" else {0, 1, 3})
    routes = list(sources.items())
    command = [*CLI, "bundle", "--profile", NAME, *(f"{tag}={p}" for tag, p in paths.items())]
    print("building", name, flush=True)
    subprocess.run([*command, "-o", out], check=True, timeout=45)
    manifest = json.loads((out / "manifest.json").read_bytes())
    image = (out / "program.so").read_bytes()
    with (out / "program.lst").open("w") as listing:
        print(name, digest(image), manifest["sections"], file=listing)
        for pc, (op, ds, off, imm) in enumerate(iter_unpack("<BBhi", image[120:])):
            print(pc, hex(op), ds & 15, ds >> 4, off, imm, file=listing)
    assert manifest["options"] == DISPATCH and manifest["elf_sha256"] == digest(image)
    assert manifest == json.loads(subprocess.check_output([*command, "--against", out / "program.so"], timeout=45))
    with TemporaryDirectory() as directory:
        wrong = Path(directory) / "wrong.so"
        wrong.write_bytes(image[:-1] + bytes([image[-1] ^ 1]))
        failed = subprocess.run([*command, "--against", wrong], capture_output=True, timeout=45)
        assert failed.returncode and b"ELF differs" in failed.stderr

    past, intermediate, current = [], [], []
    old = bundle(routes, **SCAN_DISPATCH, _layout=past)
    # Import only the pinned checkout in the reference interpreter. It
    # receives inline sources in the same order, with its original policy.
    program = ("import json, sys; sys.path.insert(0, sys.argv[1]); "
               "from rb.dispatch import bundle; from rb.build_profile import DISPATCH; "
               "sys.stdout.buffer.write(bundle(json.load(sys.stdin), **DISPATCH))")
    original = subprocess.check_output([sys.executable, "-I", "-B", "-c", program, str(reference.resolve())],
                                       input=json.dumps(routes).encode(), cwd=reference, timeout=45)
    assert old == original, "control differs from #129"
    baseline = bundle(routes, **ARITY_DISPATCH)
    assert baseline == subprocess.check_output(
        [sys.executable, "-I", "-B", "-c", program, str(prior.resolve())],
        input=json.dumps(routes).encode(), cwd=prior, timeout=45), "control differs from #130"
    ablation = {"baseline": baseline,
                "seeds": bundle(routes, **ARITY_DISPATCH, wire_seeds=True),
                "calls": bundle(routes, **ARITY_DISPATCH, cpi_slots=True),
                "both": image}
    print("codegen bytes", name, {k: len(v) for k, v in ablation.items()}, flush=True)
    width = bundle(routes, **WIDTH_DISPATCH, _layout=intermediate)
    assert image == bundle(routes, **DISPATCH, _layout=current)
    # Derive arity and byte length from the intended instruction contract.
    # Neither the generated IDL nor a dispatch table is used as the oracle.
    opening = 7 if name == "vault" else 8
    expected = {t: (opening if t == 0 else 5, 17 if name == "vault" else 25) for t in sources}
    routing = prove_dispatch(old, width, past, intermediate, expected)
    routing["final"] = inspect(image, current, expected, True)
    assert routing["final"]["elf_sha256"] == manifest["elf_sha256"]
    (out / "dispatch.json").write_text(json.dumps(routing, indent=2) + "\n")
    assert len(old) - len(width) == 8 * len(routes)
    assert len(width) - len(image) >= 16 * len(routes)
    print("proved routing", name, len(old), "->", len(width), "->", len(image), "bytes", digest(image), flush=True)
    return sources, old, width, image, manifest, ablation


async def compare(session, sources, image, manifest, out):
    rows = [dict(tag=k, source=s) for k, s in reversed(list(sources.items()))]
    result = await session.call_tool("rootbit_bundle", dict(routes=rows, profile=NAME, include_elf=True))
    data = result.structured_content
    assert not result.is_error and data and data.get("ok"), str(result.content)[:1200]
    assert data["build_manifest"] == manifest and b64decode(data["elf_base64"], validate=True) == image
    clients = {}
    for part, item in zip(manifest["handlers"], data["bindings"], strict=True):
        tag = item["tag"]
        assert part["tag"] == tag and part["source_sha256"] == digest(sources[tag].encode())
        idl = (out / f"{tag}.idl").read_bytes()
        ts = (out / f"{tag}.ts").read_bytes()
        assert part["abi_sha256"] == digest(idl) and item["abi"] == json.loads(idl)
        assert item["abi"]["linkedSelector"] == tag
        assert part["typescript_sha256"] == digest(ts) and item["typescript"].encode() == ts
        clients[tag] = item["typescript"]
    assert set(clients) == set(sources)
    return clients


def machine(name, sources, image, manifest, out):
    layout = [(s["name"], s["start_pc"], s["end_pc"]) for s in manifest["sections"]]
    proof = certify_machine(name, sources, image, layout)
    assert proof["status"] == "proved" and proof["elf_sha256"] == manifest["elf_sha256"]
    for row, handler, control in zip(proof["routes"], manifest["handlers"],
                                     proof["negative_controls"], strict=True):
        assert row["tag"] == control["tag"] == handler["tag"] and control["status"] == "refuted"
        assert row["source_sha256"] == handler["source_sha256"] and row["ir_sha256"] == handler["ir_sha256"]
        assert row["claims"] and set(row["claims"].values()) == {"proved"}
        print("machine handler", name, row["tag"], "slots", row["visited_slots"], "claims",
              len(row["claims"]), "cuts", row["cut_pcs"], "mutant rejected PC", control["pc"], flush=True)
    ratio = proof["ratio"]
    if name == "vesting":
        assert ratio["status"] == "proved" and ratio["negative_control"]["status"] == "refuted"
        assert ratio["sha256"] == digest(image[120 + 8 * ratio["entry_pc"]:])
        print("machine floor", ratio["slots"], "slots, mutant rejected PC",
              ratio["negative_control"]["pc"], ratio["sha256"], flush=True)
    else:
        assert ratio is None
    (out / "machine.json").write_text(json.dumps(proof, indent=2) + "\n")


def certify(name, sources, manifest, out):
    proof = prove(name, sources)
    for entry, handler in zip(proof["routes"], manifest["handlers"], strict=True):
        for field in ("tag", "source_sha256", "ir_sha256"):
            assert entry[field] == handler[field], (name, field)
    proof["linked_manifest"] = manifest
    (out / "proof.json").write_text(json.dumps(proof, indent=2) + "\n")
    print("proved", name, sum(len(r["claims"]) for r in proof["routes"]), "claims,",
          len(proof["negative_controls"]), "mutants refuted", flush=True)


def replay(name, old, width, image, clients, kit, ablation, out):
    control, shared = run(name, old), run(name, width)
    results = {k: run(name, value) for k, value in ablation.items()}
    trial = results["both"]
    def noncost(row):
        return {k: v for k, v in row.items() if k != "cu"}
    costs = {}
    for before, after in (("baseline", "seeds"), ("baseline", "calls"), ("seeds", "both"),
                          ("calls", "both"), ("baseline", "both")):
        savings = []
        for a, b in zip(results[before]["cases"], results[after]["cases"], strict=True):
            assert noncost(a) == noncost(b), (a, b)
            savings.append(a["cu"] - b["cu"])
        delta = len(ablation[before]) - len(ablation[after])
        info = dict(bytes_saved=delta, cu_saved=sum(savings), lower=sum(x > 0 for x in savings),
                    tied=savings.count(0), higher=sum(x < 0 for x in savings))
        print("codegen", name, before, after, info, flush=True)
        assert not info["higher"] and info["lower"] and delta > 0
        costs[before + "-" + after] = info
    report = dict(builds={k: dict(bytes=len(v), elf_sha256=digest(v), receipts=results[k])
                          for k, v in ablation.items()}, changes=costs)
    (out / "codegen.json").write_text(json.dumps(report, indent=2) + "\n")
    for before, middle, after in zip(control["cases"], shared["cases"], trial["cases"], strict=True):
        assert noncost(before) == noncost(middle) == noncost(after), (before, middle, after)
        assert after["cu"] <= middle["cu"] <= before["cu"], (before, middle, after)
    assert control["cu"] > shared["cu"] > trial["cu"]
    print("signed", name, trial["accepted"], "accepted,", trial["rejected"], "rejected, CU",
          control["cu"], "->", shared["cu"], "->", trial["cu"], flush=True)
    for row in trial["cases"]:
        if row["error"] is None:
            print(name, row["label"], row["cu"], "CU", flush=True)
    for accepted in (True, False):
        deltas = [a["cu"] - b["cu"] for a, b in zip(results["baseline"]["cases"], trial["cases"], strict=True)
                  if (a["error"] is None) == accepted]
        print(name, "accepted" if accepted else "rejected", "CU saved vs #130", sum(deltas),
              "cheaper", sum(d > 0 for d in deltas), "tied", deltas.count(0), flush=True)
    signed = run_kit(name, image, kit, clients)
    report = dict(control_elf=digest(old), width_elf=digest(width), elf=digest(image),
                  control=control, width=shared, trial=trial, kit=signed)
    (out / "replay.json").write_text(json.dumps(report, indent=2) + "\n")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--prior", type=Path, required=True)
    args = parser.parse_args()
    assert __debug__
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.reference, text=True).strip()
    assert revision == "8e9d1820617833bec9a7260a8fb23917e7ae7504"
    assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.prior, text=True).strip() == (
        "542e5aa8ab029565c204ae90226eac12cf3fa593")
    args.out.mkdir(exist_ok=True, parents=True)
    server = StdioServerParameters(command=CLI[0], args=[*CLI[1:], "mcp"], cwd=str(args.out))
    failures = []
    async with Client(server) as session:
        for name in PROGRAMS:
            out = args.out / name
            sources, old, width, image, manifest, ablation = compiled(name, out, args.reference, args.prior)
            clients = await compare(session, sources, image, manifest, out)
            print("matched CLI, MCP and benchmark", name, len(clients), "clients", flush=True)
            for fn, params in ((certify, (sources, manifest)),
                               (machine, (sources, image, manifest)),
                               (replay, (old, width, image, clients, args.kit, ablation))):
                try:
                    fn(name, *params, out)
                except Exception:
                    traceback.print_exc()
                    failures.append((name, fn.__name__))
    if failures:
        raise RuntimeError(f"failed custody checks {failures}")


if __name__ == "__main__":
    asyncio.run(main())
