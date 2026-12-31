"""Compare generated clients signed by Kit to independent offline custody replays."""
from base64 import b64decode
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from select import select
from shutil import copyfile
import subprocess

from solders.hash import Hash
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.message import Message
from solders.pubkey import Pubkey
from solders.transaction import Transaction

from tools.custody.replay import run


def check(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label}: got {actual!r}, expected {expected!r}")


def prepare(kit, name, clients):
    # Each temporary directory inherits the parent's locked npm dependencies.
    work = kit / ("custody-" + name)
    work.mkdir(exist_ok=True)
    for file in ("sdk.ts", "adapter.ts", "accounts.ts", "custody.ts"):
        copyfile(kit / file, work / file)
    imports, entries = [], []
    for tag, source in sorted(clients.items()):
        if type(tag) is not int or not 0 <= tag <= 255:
            raise ValueError("Expected a one-byte route")
        (work / f"route-{tag}.ts").write_text(source, encoding="utf-8")
        imports.append(f"import * as c{tag} from './route-{tag}.ts'")
        entries.append(f"    [{tag}, make(c{tag})],")
    registry = [*imports, "export function link(make: typeof import('./custody.ts').bind) {",
                "  return new Map([", *entries, "  ])", "}"]
    (work / "custody-clients.ts").write_text("\n".join(registry) + "\n", encoding="utf-8")
    subprocess.run([kit / "node_modules/.bin/tsc", "--strict", "--noEmit", "--target", "ES2023",
                    "--module", "NodeNext", "--allowImportingTsExtensions", "--types", "node",
                    "custody.ts"], cwd=work, check=True, timeout=120)
    return work


def verify_wire(request, output):
    # Pre-compilation checking catches errors hidden by privilege coalescing.
    calls = []
    pubkey = Pubkey.from_string
    for expected, actual in zip(request["instructions"], output["instructions"], strict=True):
        check(actual, {k: expected[k] for k in ("programId", "data", "keys")}, "Kit instruction")
        metas = [AccountMeta(pubkey(m["pubkey"]), m["isSigner"], m["isWritable"])
                 for m in expected["keys"]]
        calls.append(Instruction(pubkey(expected["programId"]), bytes.fromhex(expected["data"]), metas))
    blockhash = Hash.from_string(request["blockhash"])
    signers = [Keypair.from_seed(bytes([s["seed"]]) * 32) for s in request["signers"]]
    reference = Transaction.new_signed_with_payer(calls, pubkey(request["payer"]), signers, blockhash)
    raw = b64decode(output["transaction"], validate=True)
    tx = Transaction.from_bytes(raw)
    tx.verify()
    keys, original = tx.message.account_keys, reference.message.account_keys
    header = reference.message.header
    check(tx.message.header, header, "message privileges")
    check(keys[0], original[0], "fee payer")
    # Base58 and raw-byte sorting can permute keys within a privilege group.
    n = header.num_required_signatures
    signed = header.num_readonly_signed_accounts
    readonly = header.num_readonly_unsigned_accounts
    cuts = [0, n - signed, n, len(original) - readonly, len(original)]
    check(len(keys), len(original), "account count")
    for start, end in zip(cuts, cuts[1:]):
        check(sorted(keys[start:end], key=bytes), sorted(original[start:end], key=bytes), "account group")
    rebuilt = Message.new_with_compiled_instructions(
        n, signed, readonly, keys, blockhash, [tx.message.compile_instruction(ix) for ix in calls])
    check(raw, bytes(Transaction(signers, rebuilt, blockhash)), "Kit wire in Kit key order")
    check(raw == bytes(reference), keys == original, "default wire and key ordering")
    return raw, bytes(reference)


def comparable(result):
    rows = [{k: v for k, v in row.items() if k != "tx_sha256"} for row in result["cases"]]
    return dict(result, cases=rows)


def run_kit(name: str, elf: bytes, kit: Path, clients: dict[int, str]) -> dict:
    """Execute Kit's unmodified wire, then compare all VM outcomes with solders."""
    kit = kit.resolve()
    work = prepare(kit, name, clients)
    canonical = run(name, elf)
    counts, tags, wires = Counter(), set(), []
    with subprocess.Popen(["node", "custody.ts"], cwd=work, text=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        def sign(request):
            check(request["program"], name, "program")
            instructions = []
            for ix in request["instructions"]:
                route = ix["route"]
                counts[route if route is not None else "raw_control"] += 1
                if route is not None and ix["programId"] == request["programId"]:
                    tags.add(ix["fields"]["tag"])
                # Only malformed controls may receive the expected instruction bytes.
                fields = ("programId", "route", "keys", "data") if route is None else (
                    "programId", "route", "accounts", "fields")
                instructions.append({key: ix[key] for key in fields})
            child.stdin.write(json.dumps(dict(request, instructions=instructions)) + "\n")
            child.stdin.flush()
            if not select([child.stdout], [], [], 30)[0]:
                raise TimeoutError(f"Kit timed out in {name} {request['case']}")
            line = child.stdout.readline()
            if not line:
                raise ValueError(f"Kit stopped in {name} {request['case']}")
            raw, original = verify_wire(request, json.loads(line))
            wires.append(dict(case=request["case"], kit=sha256(raw).hexdigest(),
                              solders=sha256(original).hexdigest()))
            return raw

        try:
            replay = run(name, elf, sign=sign)
            child.stdin.close()
            check(child.wait(timeout=10), 0, "Kit signer exit code")
        finally:
            if child.poll() is None:
                child.kill()
    check(comparable(replay), comparable(canonical), f"{name} VM outcomes")
    check([r["tx_sha256"] for r in replay["cases"]], [r["kit"] for r in wires], "Kit VM input")
    check([r["tx_sha256"] for r in canonical["cases"]], [r["solders"] for r in wires], "solders VM input")
    check(tags, set(clients), "generated client route coverage")
    if not counts["create_ata"] or not counts["donate"] or not counts["raw_control"]:
        raise ValueError("Incomplete custody replay")
    package = json.loads((kit / "node_modules/@solana/kit/package.json").read_bytes())
    stats = dict(version=package["version"], instructions=dict(counts), transactions=len(wires),
                 same_wire=sum(row["kit"] == row["solders"] for row in wires), wires=wires,
                 clients={str(tag): sha256(text.encode()).hexdigest() for tag, text in clients.items()})
    print(name, "Kit", stats["version"], len(wires), "signed transactions matched", dict(counts))
    return dict(replay, kit=stats)
