"""Check CLI and stdio MCP builds against the independent #128 benchmark options."""
import argparse
import asyncio
from base64 import b64decode
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from mcp import Client, StdioServerParameters

from rb import client, ir
from rb.compiler import compile_program
from rb.language import Program
from scale.matrix import frame_values as frame, operand_reuse, word_small
from scale.matrix.run import ROOT, digest, inputs, require
from tests.test_fixed_layout import METER
from tests.test_frame_examples import DEPOSIT


CLI = [sys.executable, "-B", str(ROOT / "rootbit.py")]
PROFILE = ["--profile", "experimental"]
CHECKED = dict(operand_reuse.pair(frame.PROFILES[1])[1], wire_seeds=True, cpi_slots=True)
BOUNDED = """program bounded
input amount:u64
account state mut signer owned quote:u64
require amount <= 1000000
prove amount * 997 <= 997000000
state.quote = amount * 997
accept
"""


def emit(path, fmt, *, default=False):
    target = path.with_suffix(".default.so" if default else "." + fmt)
    flags = [] if default else PROFILE
    subprocess.run([*CLI, path, *flags, "--emit", fmt, "-o", target], cwd=path.parent,
                   check=True, stdout=subprocess.DEVNULL, timeout=45)
    return target.read_bytes()


async def call(session, tool, source, manifest, **kwargs):
    args = dict(source=source, **kwargs)
    if manifest is not None:
        args["profile"] = "experimental"
    response = await session.call_tool("rootbit_" + tool, args)
    result = response.structured_content
    require(not response.is_error and result and result.get("ok"), f"{tool}: {response.content}")
    require(result.get("build_manifest") == manifest, f"{tool}: manifest mismatch")
    if manifest is not None:
        for key in ("ir_sha256", "elf_sha256", "elf_bytes"):
            require(result[key] == manifest[key], f"{tool}: inconsistent {key}")
    return result


async def compare(session, path, source, *, checked=True, defaults=False):
    path.write_bytes(source.encode())
    metadata = {}
    blob = ir.encode_typed(source, metadata, **word_small.LOWERING)[0]
    options = CHECKED if checked else {}
    image = compile_program(blob, **options)[0]
    abi = client.interface(Program(blob), metadata)
    idl = (json.dumps(abi, indent=2) + "\n").encode()
    ts = client.typed(abi).encode()
    expected = dict(profile="experimental", policy="checked" if checked else "standard",
                    lowering=word_small.LOWERING, options=options, ir_sha256=digest(blob),
                    elf_sha256=digest(image), elf_bytes=len(image), abi_sha256=digest(idl))

    for fmt, raw in (("rbb", blob), ("so", image), ("idl", idl), ("ts", ts)):
        require(emit(path, fmt) == raw, f"{path.name}: CLI {fmt} differs from reference")
    static = json.loads(emit(path, "json"))
    manifest = static.pop("build_manifest")
    for key, value in expected.items():
        require(manifest[key] == value, f"{path.name}: incorrect {key}")

    compiled = await call(session, "compile", source, manifest, include_elf=True)
    require(b64decode(compiled["elf_base64"], validate=True) == image, f"{path.name}: MCP ELF")
    require(compiled["static_profile"] == static, f"{path.name}: static profile")
    generated = await call(session, "client", source, manifest)
    require(generated["abi"] == json.loads(idl) and generated["typescript"].encode() == ts,
            f"{path.name}: MCP client differs from reference")

    row = dict(source_sha256=digest(source.encode()), build_manifest=manifest, ts_sha256=digest(ts))
    if defaults:
        original = compile_program(ir.encode(source))[0]
        plain = await call(session, "compile", source, None, include_elf=True)
        require(original == emit(path, "so", default=True) == b64decode(plain["elf_base64"], validate=True),
                f"{path.name}: unprofiled build changed")
        row.update(default_elf_sha256=digest(original), changed=image != original)
    return row


async def check_plain(session, path, manifest):
    verified = await call(session, "verify", BOUNDED, manifest)
    args = [*CLI, "verify", path, *PROFILE, "--against"]
    cli = json.loads(subprocess.check_output([*args, path.with_suffix(".so")], timeout=45))
    proof = verified["verification"]
    require(cli["identical_rebuild"] and cli["build_manifest"] == manifest and
            cli["scope"] == verified["scope"] == "IR properties" and
            cli["status"] == proof["status"] == "proved" and
            cli["accepting_paths"] == proof["accepting_paths"] and
            any(p["proofs"] for p in proof["accepting_paths"]), "missing or different IR proof")
    wrong = path.with_suffix(".wrong.so")
    wrong.write_bytes(path.with_suffix(".so").read_bytes() + b"\0")
    failed = subprocess.run([*args, wrong], capture_output=True, timeout=45)
    require(failed.returncode != 0 and b"ELF differs" in failed.stdout, "wrong ELF accepted")

    before = {"state": {"quote": 1}}
    step = {"amount": 2}
    success = await call(session, "simulate", BOUNDED, manifest, accounts=before, inputs=step)
    rollback = await call(session, "simulate_batch", BOUNDED, manifest, accounts=before,
                          instructions=[step, {"amount": 1000001}])
    require(success["status"] == 0 and success["accounts"] == {"state": {"quote": 1994}},
            "wrong quote")
    require(rollback["status"] == 13 and rollback["failed_index"] == 1 and
            rollback["accounts"] == before, "missing rollback")
    return dict(verification=proof, identical_rebuild=True, wrong_elf_rejected=True,
                simulate=success, simulate_batch=rollback)


def reject_flags(path):
    output = path.with_suffix(".rejected.so")
    controls = [[path, "--profile", "unknown"], [path.with_suffix(".rbb"), *PROFILE]]
    controls.extend([path, *PROFILE, flag] for flag in ("--no-opt", "--optimize-checked", "--no-fast-returns"))
    for src, *flags in controls:
        result = subprocess.run([*CLI, src, *flags, "-o", output], capture_output=True, timeout=45)
        require(result.returncode != 0 and b"--profile" in result.stderr and not output.exists(),
                f"invalid profile combination {src.name} {flags}")
    return [[src.suffix, *flags] for src, *flags in controls]


async def run(session, directory, matrix):
    plain = directory / "bounded.root"
    examples = {"bounded": await compare(session, plain, BOUNDED, checked=False, defaults=True)}
    for name, source in (("meter", METER), ("deposit", DEPOSIT)):
        examples[name] = await compare(session, directory / f"{name}.root", source, defaults=True)
    require(examples["meter"]["changed"] or examples["deposit"]["changed"],
            "checked controls do not distinguish the experimental profile")
    report = dict(examples=examples, rejected_flags=reject_flags(directory / "meter.root"),
                  plain=await check_plain(session, plain, examples["bounded"]["build_manifest"]))
    if matrix:
        rows = []
        for program in inputs(set(range(1, 50))):
            print("profile", program.number, program.path, flush=True)
            source = (ROOT / program.path).read_bytes().decode()
            row = await compare(session, directory / f"{program.number}.root", source)
            rows.append(dict(number=program.number, path=str(program.path), **row))
        require([row["number"] for row in rows] == list(range(1, 50)), "incomplete matrix")
        report.update(matrix=rows, matrix_elf_bytes=sum(row["build_manifest"]["elf_bytes"] for row in rows))
        require(report["matrix_elf_bytes"] == 140480, "changed #128 control size")
    return report


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--matrix", action="store_true", help="also check all 49 standalone programs")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        server = StdioServerParameters(command=CLI[0], args=[*CLI[1:], "mcp"], cwd=tmp)
        async with Client(server) as session:
            report = await run(session, Path(tmp), args.matrix)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("CLI, stdio MCP and #128 matched", len(report["examples"]), "examples,",
          len(report.get("matrix", [])), "standalone programs,", report.get("matrix_elf_bytes", 0),
          "standalone ELF bytes")


if __name__ == "__main__":
    asyncio.run(main())
