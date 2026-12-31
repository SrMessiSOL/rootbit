"""Two generated clients, real Kit signatures, and an independent LiteSVM bank in CI."""
import argparse
import asyncio
from base64 import b64decode
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from struct import pack
import subprocess
import sys

from mcp import Client, StdioServerParameters
from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

ROOT = Path(__file__).resolve().parents[2]
BALANCE = 10**9
MAX = (1 << 64) - 1
PROGRAM = Pubkey.from_bytes(bytes([92]) * 32)
PAYER = Keypair.from_seed(bytes(32))
ACTOR = Keypair.from_seed(bytes([1]) * 32)
RECIPIENT = Keypair.from_seed(bytes([2]) * 32).pubkey()
FILES = {"counter": "rb/templates/counter.root", "move": "examples/v24/move.root"}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def cases():
    # name, initial raw units, instructions, expected final units, status, failing index
    yield "counter", [7], [2, 3], [12], 0, None
    yield "counter", [7], [2, 0], [7], 13, 1
    yield "counter", [0], [MAX], [MAX], 0, None
    yield "counter", [0], [MAX, 1], [0], 11, 1
    yield "counter", [3], list(range(1, 9)), [39], 0, None
    yield "move", [7, 2], [3, 4], [0, 9], 0, None
    yield "move", [7, 2], [6, 2], [7, 2], 11, 1
    yield "move", [7, 2], [0, 8], [7, 2], 13, 0
    yield "move", [7, MAX - 1], [1, 1], [7, MAX - 1], 11, 1
    yield "move", [MAX, 0], [1 << 53 | 1, 1], [MAX - (1 << 53) - 2, (1 << 53) + 2], 0, None


async def call(client, tool, **arguments):
    result = await client.call_tool("rootbit_" + tool, dict(arguments, profile="experimental"))
    data = result.structured_content
    require(not result.is_error and data and data.get("ok"), f"{tool}: {result.content}")
    require(data["build_manifest"]["elf_sha256"] == data["elf_sha256"], "profiled ELF mismatch")
    return data


async def generate(client, kit):
    products = {}
    for name, rel in FILES.items():
        source = (ROOT / rel).read_text()
        compiled = await call(client, "compile", source=source, include_elf=True)
        generated = await call(client, "client", source=source)
        image = b64decode(compiled["elf_base64"], validate=True)
        require(digest(image) == compiled["elf_sha256"] == generated["elf_sha256"], "ELF mismatch")
        require(compiled["ir_sha256"] == generated["ir_sha256"], "IR mismatch")
        require(compiled["build_manifest"] == generated["build_manifest"], "manifest mismatch")
        path = kit / (name + ".ts")
        path.write_text(generated["typescript"], encoding="utf-8")
        cli = kit / (name + ".cli.ts")
        subprocess.run([sys.executable, "-B", str(ROOT / "rootbit.py"), str(ROOT / rel),
                        "--profile", "experimental", "--emit", "ts", "-o", str(cli)], cwd=kit, check=True)
        require(path.read_bytes() == cli.read_bytes(), "MCP and CLI generated different TypeScript")
        products[name] = source, image
    subprocess.run(["npm", "run", "check"], cwd=kit, check=True, timeout=120)
    return products


def decode_checked(output, metas, instructions, reference):
    # Check privileges before serializing. Transaction-wide writable privilege
    # coalescing could otherwise hide an individual instruction mismatch.
    expected_keys = [dict(pubkey=str(m.pubkey), isSigner=m.is_signer, isWritable=m.is_writable)
                     for m in metas]
    for row, ix in zip(output["instructions"], instructions, strict=True):
        require(row["programId"] == str(PROGRAM), "program ID mismatch")
        require(row["keys"] == expected_keys, "ordered account privileges mismatch")
        require(bytes.fromhex(row["data"]) == ix.data, "instruction data mismatch")
    require(b64decode(output["message"], validate=True) == bytes(reference.message), "message mismatch")
    wire = b64decode(output["transaction"], validate=True)
    require(wire == bytes(reference), "signed bytes mismatch")
    transaction = Transaction.from_bytes(wire)
    transaction.verify()
    return transaction


def negative_controls(output, metas, calls, reference):
    for field in ("isSigner", "isWritable", "data"):
        wrong = deepcopy(output)
        row = wrong["instructions"][0]
        if field == "data":
            row[field] = row[field][2:]
        else:
            row["keys"][0][field] = False
        try:
            decode_checked(wrong, metas, calls, reference)
        except ValueError as error:
            require("mismatch" in str(error), "unexpected control failure")
        else:
            raise AssertionError(f"missed incorrect {field}")


async def replay(client, kit, product, name, before, amounts, after, status, failed):
    source, image = product
    keys = {"state": ACTOR.pubkey()} if name == "counter" else {
        "source": ACTOR.pubkey(), "destination": RECIPIENT}
    metas = [AccountMeta(key, i == 0, True) for i, key in enumerate(keys.values())]

    def state(values):
        return {role: {"value": value} for role, value in zip(keys, values, strict=True)}

    receipt = await call(client, "simulate_batch", source=source, accounts=state(before),
                         instructions=[{"amount": value} for value in amounts])
    vm = LiteSVM()
    blockhash = vm.latest_blockhash()
    request = dict(program=name, programId=str(PROGRAM), blockhash=str(blockhash),
                   accounts={k: str(v) for k, v in keys.items()}, amounts=list(map(str, amounts)))
    raw = subprocess.check_output(["node", "sign.ts"], input=json.dumps(request),
                                  cwd=kit, text=True, timeout=30)
    output = json.loads(raw)
    calls = [Instruction(PROGRAM, pack("<Q", n), metas) for n in amounts]
    reference = Transaction.new_signed_with_payer(calls, PAYER.pubkey(), [PAYER, ACTOR], blockhash)
    transaction = decode_checked(output, metas, calls, reference)
    if status == 0 and len(amounts) == 2:
        negative_controls(output, metas, calls, reference)

    # Execute the signed transaction deserialized from Kit, not the Python reference.
    vm.add_program(PROGRAM, image)
    vm.set_account(PAYER.pubkey(), Account(BALANCE, b"", Pubkey.default()))
    for key, value in zip(keys.values(), before, strict=True):
        vm.set_account(key, Account(BALANCE, pack("<Q", value), PROGRAM))
    result = vm.send_transaction(transaction)
    is_error = isinstance(result, FailedTransactionMetadata)
    expected = None if failed is None else TransactionErrorInstructionError(
        failed, InstructionErrorCustom(status))
    require((result.err() if is_error else None) == expected, f"unexpected failure at {name} {amounts}")
    meta = result.meta() if is_error else result
    require(meta.fee() == 10000 and not any(meta.inner_instructions()), "fee or CPI mismatch")
    require(vm.get_balance(PAYER.pubkey()) == BALANCE - meta.fee(), "wrong fee payer balance")
    for key, value in zip(keys.values(), after, strict=True):
        require(vm.get_account(key) == Account(BALANCE, pack("<Q", value), PROGRAM),
                "incorrect account or rollback")
    observed = dict(status=status, accounts=state(after), compute_units=meta.compute_units_consumed(),
                    failed_index=failed, fee=meta.fee(), count=len(amounts),
                    elf_sha256=digest(image), transaction_sha256=digest(bytes(transaction)))
    for field, value in observed.items():
        require(receipt[field] == value, f"MCP vs Kit mismatch at {name} {amounts} {field}")
    print(name, amounts, status, failed, observed["compute_units"], observed["transaction_sha256"])
    return dict(request=request, initial=state(before), result=observed,
                message_sha256=digest(bytes(transaction.message)))


def decimal_roundtrip(kit, products, results):
    # Send the same vectors through Node's native JSON parser and stringifier.
    # Store string amounts in the downloadable fixture as well.
    def decimal(accounts):
        return {role: {"value": str(fields["value"])} for role, fields in accounts.items()}

    fixtures = []
    for row in results:
        request, expected = row["request"], row["result"]
        row["initial"] = decimal(row["initial"])
        expected["accounts"] = decimal(expected["accounts"])
        fixtures.append(dict(source=products[request["program"]][0],
                             instructions=[{"amount": n} for n in request["amounts"]],
                             accounts=row["initial"], expected=expected))
    raw = subprocess.check_output(["node", str(Path(__file__).resolve().with_name("decimal.mjs")),
                                   sys.executable, str(ROOT / "rootbit.py")],
                                  cwd=kit, text=True, input=json.dumps(fixtures), timeout=110)
    require(json.loads(raw) == {"cases": len(results)}, "Node MCP decimal replay incomplete")
    print("Node MCP decimal receipts matched", len(results))


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kit", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    kit = args.kit.resolve()
    server = StdioServerParameters(command=sys.executable, args=["-B", str(ROOT / "rootbit.py"), "mcp"],
                                   cwd=str(kit))
    async with Client(server) as client:
        products = await generate(client, kit)
        results = [await replay(client, kit, products[case[0]], *case) for case in cases()]
    decimal_roundtrip(kit, products, results)
    info = json.loads((kit / "node_modules/@solana/kit/package.json").read_bytes())
    report = dict(revision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  kit=info["version"], mcp=version("mcp"), solders=version("solders"),
                  node=subprocess.check_output(["node", "--version"], text=True).strip(),
                  clients={name: digest((kit / (name + ".ts")).read_bytes()) for name in products},
                  mcp_field_encodings=["integer", "decimal"], cases=results)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print("MCP and Kit", info["version"], len(results), "signed transactions matched")


if __name__ == "__main__":
    asyncio.run(main())
