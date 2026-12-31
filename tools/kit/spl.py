"""Replay the pinned RootScript SPL demo through MCP, real Kit and LiteSVM."""
import argparse
import asyncio
from base64 import b64decode
from functools import partial
import json
from pathlib import Path
import subprocess
import sys

from mcp import Client, StdioServerParameters
from solders.message import Message
from solders.transaction import Transaction

from interop.rootscript.check import check, transfer
from roundtrip import ROOT, call, digest
from scale.foundation.paired import ACTOR, PAYER


async def generate(client, kit, path, build):
    source = path.read_text(encoding="utf-8")
    check(digest(source.encode()), build["source_sha256"], "RootScript source")
    command = [sys.executable, "-B", ROOT / "rootbit.py", "build", path, "--profile", "experimental"]

    def emit(kind):
        target = kit / f"cli-transfer.{kind}"
        subprocess.run([*command, "--emit", kind, "-o", target], cwd=kit, check=True, timeout=60)
        return target.read_bytes()

    params = dict(source=source, profile="experimental")
    compiled = await call(client, "compile", **params, include_elf=True)
    generated = await call(client, "client", **params)
    image = b64decode(compiled["elf_base64"], validate=True)
    typescript = generated["typescript"].encode()
    manifest = json.loads(emit("json"))["build_manifest"]
    check(manifest["profile"], "experimental", "CLI profile")
    for product in (compiled, generated):
        check(product["build_manifest"], manifest, "MCP build")
        check(product["elf_sha256"], digest(image), "MCP ELF")
        check(product["ir_sha256"], manifest["ir_sha256"], "MCP IR")
    check(manifest["elf_sha256"], digest(image), "manifest ELF")
    check(digest(emit("so")), digest(image), "CLI ELF")
    check(emit("ts"), typescript, "CLI TypeScript")
    check(digest(typescript), build["client_sha256"], "original RootScript client")
    idl = emit("idl")
    check(digest(idl), manifest["abi_sha256"], "manifest ABI")
    check(json.loads(idl), generated["abi"], "MCP ABI")
    (kit / "token-transfer.ts").write_bytes(typescript)
    subprocess.run([kit / "node_modules/.bin/tsc", "--strict", "--noEmit", "--target", "ES2023",
                    "--module", "NodeNext", "--allowImportingTsExtensions", "--types", "node",
                    "spl.ts"], cwd=kit, check=True, timeout=120)
    return params, manifest, image


def sign(kit, audit, request, oracle, reference):
    output = json.loads(subprocess.check_output(["node", "spl.ts"], cwd=kit, text=True,
                                               input=json.dumps(request), timeout=30))
    raw = b64decode(output["transaction"], validate=True)
    tx = Transaction.from_bytes(raw)
    tx.verify()
    canonical = oracle.message
    keys = tx.message.account_keys
    original = canonical.account_keys
    # Kit and solders can order same-role addresses differently. Keep the two
    # signers fixed and allow permutations only within each non-signer pair.
    check(keys[:2], original[:2], "payer and owner")
    check(sorted(keys[2:4], key=bytes), sorted(original[2:4], key=bytes), "writable keys")
    check(sorted(keys[4:], key=bytes), sorted(original[4:], key=bytes), "read-only keys")
    blockhash = canonical.recent_blockhash
    rebuilt = Message.new_with_compiled_instructions(
        2, 1, 2, keys, blockhash, [tx.message.compile_instruction(ix) for ix in reference])
    expected = Transaction([PAYER, ACTOR], rebuilt, blockhash)
    check(b64decode(output["message"], validate=True), bytes(rebuilt), "Kit message")
    check(raw, bytes(expected), "Kit signatures and serialized transaction")
    check(raw == bytes(oracle), keys == original, "wire equality and static account order")
    audit.update(kit_keys=list(map(str, keys)), solders_keys=list(map(str, original)),
                 identical_order=keys == original, message_sha256=digest(bytes(canonical)),
                 transaction_sha256=digest(bytes(oracle)))
    return output["instructions"], tx


async def replay(client, kit, interop, params, manifest, image, baseline, same_image):
    amounts, error = baseline["amounts"], baseline["error"]
    audit = {}
    actual = transfer(image, interop, amounts, error, sign=partial(sign, kit, audit))
    receipt = await call(client, "simulate_spl", **params, amounts=list(map(str, amounts)))
    for field in ("message_sha256", "transaction_sha256"):
        check(audit[field], baseline[field], f"original solders {field}")
        check(receipt[field], audit[field], f"MCP solders {field}")
    for field in ("client_instructions", "error", "error_index", "fee", "cpis", "balances"):
        check(actual[field], baseline[field], f"original fixture {field}")
    if same_image:
        check(actual["compute_units"], baseline["compute_units"], "original fixture CU")
    expected = dict(build_manifest=manifest, elf_sha256=digest(image), count=len(amounts),
                    status=error or 0, failed_index=actual["error_index"], fee=actual["fee"],
                    compute_units=actual["compute_units"], cpis=actual["cpis"],
                    transfers=[dict(index=i, amount=str(n)) for i, n in enumerate(amounts) if n],
                    balances=list(map(str, actual["balances"])))
    for field, value in expected.items():
        check(receipt[field], value, f"MCP vs Kit {field}")
    print("SPL", amounts, "status", receipt["status"], "balances", receipt["balances"],
          "CU", actual["compute_units"], "same default account order", audit["identical_order"])
    return dict(kit=actual, solders=audit, mcp=receipt)


async def main():
    parser = argparse.ArgumentParser()
    for flag in ("kit", "interop", "out"):
        parser.add_argument("--" + flag, required=True, type=Path)
    args = parser.parse_args()
    kit, interop = args.kit.resolve(), args.interop.resolve()
    original = json.loads((interop / "rootscript.json").read_bytes())
    build, = [b for b in original["builds"] if b["example"] == "token-transfer"]
    cases = original["signed_spl"]
    check([row["amounts"] for row in cases], [[3], [3, 4], [0], [8], [6, 2]], "SPL coverage")
    server = StdioServerParameters(command=sys.executable, args=["-B", str(ROOT / "rootbit.py"), "mcp"],
                                   cwd=str(kit))
    async with Client(server) as client:
        params, manifest, image = await generate(client, kit, interop / "token-transfer.root", build)
        same_image = digest(image) == build["elf_sha256"]
        results = [await replay(client, kit, interop, params, manifest, image, row, same_image)
                   for row in cases]
    package = json.loads((kit / "node_modules/@solana/kit/package.json").read_bytes())
    report = dict(rootbit=original["rootbit"], rootscript=original["rootscript"], kit=package["version"],
                  build_manifest=manifest, original_build=build, same_elf=same_image, cases=results)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print("RootScript, MCP and Kit matched all", len(cases), "signed SPL executions")


if __name__ == "__main__":
    asyncio.run(main())
