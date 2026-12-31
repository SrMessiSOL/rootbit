"""Exercise upstream examples and a named Anchor call with this Rootbit checkout."""
import json
import platform
import shutil
import subprocess
import sys
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from struct import pack
from urllib.request import urlopen

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.token.state import TokenAccount, TokenAccountState
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

from rb import ir
from rb.compiler import compile_program
from scale.foundation.paired import ACTOR, PAYER, PROGRAM, SYSTEM
from scale.foundation.token import cpi_trace


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def check(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label}: got {actual!r}, expected {expected!r}")


def build(cli, project, out, original, mutation, expected_error):
    source = project / "main.rootscript"
    # Use stdout so a failed regeneration cannot pass by leaving the golden file behind.
    generated = subprocess.check_output([cli, "compile", source, "-o", "-"])
    check(generated, (project / "main.root").read_bytes(), project.name)
    (out / f"{project.name}.root").write_bytes(generated)
    root = project / "generated.root"
    root.write_bytes(generated)
    command = [sys.executable, "-B", "rootbit.py", "build", root]
    elf = out / f"{project.name}.so"
    subprocess.run([*command, "-o", elf], check=True)
    image = elf.read_bytes()
    check(image[:4], b"\x7fELF", "Rootbit output")
    reference = compile_program(ir.encode(generated.decode()))[0]
    if image != reference:
        raise ValueError(f"{project.name} CLI and compiler API ELFs differ")
    client = out / f"{project.name}.mts"
    subprocess.run([*command, "--emit", "ts", "-o", client], check=True)
    subprocess.run([*command, "--emit", "idl", "-o", client.with_suffix(".idl")], check=True)

    bad = project / "invalid.rootscript"
    text = source.read_text()
    check(text.count(original), 1, "mutation site")
    bad.write_text(text.replace(original, mutation))
    result = subprocess.run([cli, "compile", bad, "-o", "-"], capture_output=True, text=True)
    check(result.returncode, 1, "invalid program exit")
    check(result.stdout, "", "invalid program emitted source")
    if expected_error not in result.stderr:
        raise ValueError(result.stderr)
    return image, dict(example=project.name, source_sha256=sha256(generated).hexdigest(),
                       golden_match=True, cli_matches_api=True, elf_sha256=sha256(image).hexdigest(),
                       client_sha256=sha256(client.read_bytes()).hexdigest(),
                       elf_bytes=len(image), rejected=expected_error)


def anchor_swap(cli, project, out):
    """Independently derive the expected CPI from the unmodified Raydium CPMM IDL."""
    revision = "e7e0c96fe77bcf6a020b84a44c47a722aac8e359"
    url = (f"https://raw.githubusercontent.com/raydium-io/raydium-idl/{revision}/"
           "raydium_cpmm/raydium_cp_swap.json")
    path = project / "idls/raydium_cp_swap.json"
    path.parent.mkdir(parents=True)
    with urlopen(url, timeout=30) as response:
        path.write_bytes(response.read())
    check(output("git", "hash-object", path), "923d272a4e56643ef7fece05ca137c036b0295de", "IDL blob")
    idl = json.loads(path.read_bytes())
    name = "swap_base_input"
    ix, = [i for i in idl["instructions"] if i["name"] == name]
    check(ix["args"], [{"name": "amount_in", "type": "u64"},
                       {"name": "minimum_amount_out", "type": "u64"}], "swap signature")
    check(bytes(ix["discriminator"]), sha256(b"global:swap_base_input").digest()[:8], "Anchor tag")
    check(len(ix["accounts"]), 13, "swap role count")
    header = """program trade
import pool from "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C"
input amount_in:u64 minimum_amount_out:u64
account payer signer
account authority
account amm_config
account pool_state mut
account input_token_account mut
account output_token_account mut
account input_vault mut
account output_vault mut
account input_token_program
account output_token_program
account input_token_mint
account output_token_mint
account observation_state mut
"""
    # Reverse the caller's named fields to distinguish IDL order from source order.
    fields = ", ".join(a["name"] for a in reversed(ix["accounts"]))
    call = f"pool.swap_base_input(amount_in, minimum_amount_out, {{ {fields} }})"
    (project / "main.rootscript").write_text(header + call + "\naccept\n")
    modes = {(False, False): "read", (True, False): "write", (False, True): "sign"}
    metas = []
    for role in ix["accounts"]:
        mode = modes[role.get("writable", False), role.get("signer", False)]
        metas.append(f"{mode}({role['name']})")
    data = [f"u8({b})" for b in ix["discriminator"]]
    data.extend(f"{arg['type']}({arg['name']})" for arg in ix["args"])
    expected = f"invoke(pool, [{', '.join(metas)}], [{','.join(data)}])"
    declaration = f'callee pool "{idl["address"]}"\n'
    expected_header = header.replace(header.splitlines(keepends=True)[1], declaration)
    (project / "main.root").write_text(expected_header + expected + "\naccept\n")
    _, report = build(cli, project, out, "account payer signer", "account payer", "`payer` must sign")
    return dict(report, idl_revision=revision, idl_sha256=sha256(path.read_bytes()).hexdigest(),
                instruction=name, roles=len(metas), generated_call=expected)


def checked_instruction(row, expected):
    """Compare before message compilation can coalesce duplicate keys or privileges."""
    keys = [AccountMeta(Pubkey.from_string(m["pubkey"]), m["isSigner"], m["isWritable"])
            for m in row["keys"]]
    ix = Instruction(Pubkey.from_string(row["programId"]), bytes.fromhex(row["data"]), keys)
    check(ix.program_id, expected.program_id, "client program")
    check(ix.accounts, expected.accounts, "client account order and privileges")
    check(ix.data, expected.data, "client payload")
    return ix


def reject_mutations(row, expected):
    for index, field in [(2, "isWritable"), (3, "isSigner"), (None, "data")]:
        mutated = deepcopy(row)
        if index is None:
            mutated["data"] = mutated["data"][:-2]
        else:
            mutated["keys"][index][field] = False
        try:
            checked_instruction(mutated, expected)
        except ValueError:
            continue
        raise ValueError(f"client comparison accepted altered {field}")


def transfer(image, out, amounts, error, *, sign=None):
    """Independent transfer contract. All mutations roll back on first failure."""
    spl = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
    mint, src, dst, recipient = (Pubkey.from_bytes(bytes([i]) * 32) for i in range(80, 84))
    payer, owner = PAYER.pubkey(), ACTOR.pubkey()

    def wallet(authority, quantity):
        data = bytes(TokenAccount(mint, authority, quantity, None, TokenAccountState.Initialized, None, 0))
        return Account(10**8, data, spl)

    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    state = {payer: Account(10**9, b"", SYSTEM), owner: Account(10**9, b"", SYSTEM),
             src: wallet(owner, 7), dst: wallet(recipient, 5)}
    for key, account in state.items():
        vm.set_account(key, account)
    metas = [AccountMeta(key, key == owner, key in (src, dst)) for key in (spl, src, dst, owner)]
    reference = [Instruction(PROGRAM, pack("<Q", amount), metas) for amount in amounts]
    request = dict(programId=str(PROGRAM), amounts=list(map(str, amounts)),
                   accounts=dict(source=str(src), destination=str(dst), authority=str(owner)))
    blockhash = vm.latest_blockhash()
    oracle = Transaction.new_signed_with_payer(reference, payer, [PAYER, ACTOR], blockhash)
    if sign is None:
        payload = json.dumps(request, indent=2) + "\n"
        rows = json.loads(subprocess.check_output(["node", out / "transfer.mjs"], input=payload, text=True))
        if amounts == [3, 4]:
            (out / "transfer.json").write_text(payload)
    else:
        rows, tx = sign(dict(request, blockhash=str(blockhash)), oracle, reference)
    instructions = [checked_instruction(row, ix) for row, ix in zip(rows, reference, strict=True)]
    if amounts == [3, 4]:
        reject_mutations(rows[0], reference[0])
    if sign is None:
        tx = Transaction.new_signed_with_payer(instructions, payer, [PAYER, ACTOR], blockhash)
        check(bytes(tx.message), bytes(oracle.message), "serialized transaction message")
        check(bytes(tx), bytes(oracle), "signed transaction")
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    expected = None if error is None else TransactionErrorInstructionError(
        len(amounts) - 1, InstructionErrorCustom(error))
    check(result.err() if failed else None, expected, f"transaction {amounts}")
    meta = result.meta() if failed else result
    trace = cpi_trace(meta, tx)
    expected_calls = [[(2, spl, [src, dst, owner], pack("<BQ", 3, value))] if value else []
                      for value in amounts]
    check(trace, expected_calls, "ordered CPI bytes and accounts")
    check(meta.fee(), 10_000, "signature fees")
    moved = 0 if failed else sum(amounts)
    state[src], state[dst] = wallet(owner, 7 - moved), wallet(recipient, 5 + moved)
    state[payer] = Account(10**9 - meta.fee(), b"", SYSTEM)
    for key, account in state.items():
        check(vm.get_account(key), account, f"committed account {key}")
    return dict(amounts=amounts, error=error, error_index=len(amounts) - 1 if failed else None,
                fee=meta.fee(), compute_units=meta.compute_units_consumed(),
                cpis=sum(map(len, trace)), balances=[7 - moved, 5 + moved],
                client_instructions=rows, message_sha256=sha256(bytes(tx.message)).hexdigest(),
                transaction_sha256=sha256(bytes(tx)).hexdigest())


def main(upstream, cli, out):
    check(Path(ir.__file__).resolve().parent, Path.cwd() / "rb", "compiler location")
    examples = upstream / "examples"
    _, memo = build(cli, examples / "memo", out, "memo.addMemo(", "memo.addMemoo(",
                    "has no instruction `addMemoo`")
    image, token = build(cli, examples / "token-transfer", out, "destination mut token",
                         "destination token", "`destination` must be writable")
    swap = anchor_swap(cli, upstream.parent / "raydium-cpmm", out)
    shutil.copyfile("sdk/index.ts", out / "sdk.mts")
    shutil.copyfile(Path(__file__).with_name("transfer.mjs"), out / "transfer.mjs")
    cases = [transfer(image, out, amounts, error) for amounts, error in
             [([3], None), ([3, 4], None), ([0], 13), ([8], 1), ([6, 2], 1)]]
    report = dict(rootbit=output("git", "rev-parse", "HEAD"),
                  rootscript=output("git", "-C", upstream, "rev-parse", "HEAD"),
                  rust=output("rustc", "+1.98.1", "-V"), python=platform.python_version(),
                  node=output("node", "--version"), sdk_sha256=sha256((out / "sdk.mts").read_bytes()).hexdigest(),
                  solders=version("solders"), builds=[memo, token, swap], signed_spl=cases)
    text = json.dumps(report, indent=2, sort_keys=True)
    (out / "rootscript.json").write_text(text + "\n")
    print("RootScript, Rootbit CLI and TypeScript SDK with signed LiteSVM transactions")
    for case in cases:
        status = "committed" if case["error"] is None else (
            f"reverted at instruction {case['error_index'] + 1} with code {case['error']}")
        print(f"Send {case['amounts']}  {status}  balances [7, 5] to {case['balances']}  fee {case['fee']}")


if __name__ == "__main__":
    main(*(Path(value) for value in sys.argv[1:]))
