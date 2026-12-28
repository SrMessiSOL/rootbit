"""Signed, local subsets of the pinned Solana Foundation examples.

Counters are program-owned writable u64s without overflow. Levers toggle
one boolean. Account checks use distinct read-only roles and isolate
failure causes apart from explicitly ordered cases. The validation program
uses the fixed test program ID for its ownership check. It must be rebuilt
for another ID. Logs and general parity are out of scope.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorFieldless, TransactionErrorInstructionError

from rb.dispatch import bundle


HERE = Path(__file__).resolve().parent
PROGRAM = Pubkey.from_string("Fg6PaFpoGXkYsidMpWTK6W2BeZ7FEfcYkg476zPFsLnS")
SYSTEM = Pubkey.default()
STATE, NEW, CHANGED, OTHER = (Pubkey.from_bytes(bytes([i])*32) for i in range(33, 37))
PAYER, ACTOR = (Keypair.from_seed(bytes([i])*32) for i in (37, 38))
OPTIONS = dict(compact_math=True, compact_predicates=True, register_alloc=True,
               typed_ranges=True, private_spills=True, field_ranges=True, decode_first=True)


def compile_example(example, variant):
    errors = {"accounts": "NotEnoughAccountKeys"}
    selector = 0
    if example == "counter":
        name = "counter.root"
    elif example == "lever":
        name = f"lever_{variant}.root"
        selector = 1
        errors["custom.18"] = "InvalidInstructionData"
    elif example == "checking-accounts":
        name = f"checking_accounts_{variant}.root"
        errors.update({"custom.16": "AccountAlreadyInitialized", "custom.17": "UninitializedAccount",
                       "owner.changed": "IncorrectProgramId", "target.system": "IncorrectProgramId"})
        if variant == "pinocchio":
            errors["signer.sender"] = "MissingRequiredSignature"
    else:
        raise ValueError(example)
    source = (HERE / name).read_text(encoding="utf8")
    return bundle([(selector, source)], errors=errors, **OPTIONS)


def increments(variant):
    # The last case must undo the successful increment in the same transaction.
    accounts = [AccountMeta(STATE, False, True)]
    for value, count, late in ((0, 1, False), (2**64 - 2, 1, False), (9, 3, False),
                               (7, 0, True), (8, 1, True)):
        before = {STATE: Account(10**8, pack("<Q", value), PROGRAM)}
        calls = [Instruction(PROGRAM, b"\0", accounts)] * count
        if late:
            calls.append(Instruction(PROGRAM, b"\0", []))
        after = before if late else {STATE: Account(10**8, pack("<Q", value + count), PROGRAM)}
        yield f"{value} + {count}" + (" then missing" if late else ""), before, calls, after, (
            "NotEnoughAccountKeys" if late else None), False


def validations(variant):
    for name, expected in (
        ("valid", None), ("missing", "NotEnoughAccountKeys"),
        ("unsigned", "MissingRequiredSignature" if variant == "pinocchio" else None),
        ("funded", "AccountAlreadyInitialized"), ("empty", "UninitializedAccount"),
        ("funded and empty", "AccountAlreadyInitialized"),
        ("owner", "IncorrectProgramId"), ("system", "IncorrectProgramId"),
    ):
        signed = name != "unsigned"
        system = OTHER if name == "system" else SYSTEM
        before = {ACTOR.pubkey(): Account(10**8, b"", SYSTEM),
                  NEW: Account(10**8, b"", SYSTEM) if "funded" in name else None,
                  CHANGED: None if "empty" in name else Account(10**8, b"", SYSTEM if name == "owner" else PROGRAM)}
        if system == OTHER:
            before[OTHER] = Account(10**8, b"", SYSTEM)
        metas = [AccountMeta(ACTOR.pubkey(), signed, False)]
        metas.extend(AccountMeta(k, False, False) for k in (NEW, CHANGED, system))
        call = Instruction(PROGRAM, b"\0", metas[:3] if name == "missing" else metas)
        yield name, before, [call], before, expected, signed


def toggles(variant):
    # Native uses a Borsh length. Pinocchio uses a switch discriminator.
    prefix = pack("<I", 1) if variant == "native" else b"\1"
    for bit, names in ((0, b"A"), (1, b"B"), (1, b"AB"), (0, b"\xff"), (1, b"A\xff")):
        before = {STATE: Account(10**8, bytes([bit]), PROGRAM)}
        calls = [Instruction(PROGRAM, prefix + bytes([n]), [AccountMeta(STATE, False, True)]) for n in names]
        failure = names[-1] > 127
        after = before if failure else {STATE: Account(10**8, bytes([bit ^ (len(names) % 2)]), PROGRAM)}
        yield f"toggle {bit} with {names.hex()}", before, calls, after, (
            "InvalidInstructionData" if failure else None), False


def execute(image, case):
    name, before, calls, after, error, signed = case
    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    vm.set_account(PAYER.pubkey(), Account(10**9, b"", SYSTEM))
    for key, account in before.items():
        if account is not None:
            vm.set_account(key, account)
    tx = Transaction.new_signed_with_payer(calls, PAYER.pubkey(), [PAYER, ACTOR] if signed else [PAYER],
                                          vm.latest_blockhash())
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    actual = result.err() if failed else None
    expected = TransactionErrorInstructionError(len(calls)-1, getattr(InstructionErrorFieldless, error)) if error else None
    if actual != expected:
        raise ValueError((name, actual, expected))
    meta = result.meta() if failed else result
    for key, account in after.items():
        if vm.get_account(key) != account:
            raise ValueError((name, key, vm.get_account(key), account))
    if (any(meta.inner_instructions()) or vm.get_balance(PAYER.pubkey()) != 10**9 - meta.fee()
            or meta.compute_units_consumed() <= 0):
        raise ValueError((name, "unexpected effects or cost"))
    return dict(name=name, error=error, fee=meta.fee(), tx_sha256=sha256(bytes(tx)).hexdigest()), meta.compute_units_consumed()


def run(elf_dir=None, allow_missing=False):
    rows = []
    for example, folder, cases_for in (("counter", "counter/{}/program", increments),
                                       ("checking-accounts", "checking-accounts/{}/program", validations),
                                       ("lever", "cross-program-invocation/{}/programs/lever", toggles)):
        for variant in ("native", "pinocchio"):
            path = "basics/" + folder.format(variant)
            rootbit = compile_example(example, variant)
            peer = None
            if elf_dir is not None:
                file = elf_dir / (path + ".so")
                if file.is_file() or not allow_missing:
                    peer = file.read_bytes()
            cases = []
            for case in cases_for(variant):
                receipt, cost = execute(rootbit, case)
                peer_cost = None
                if peer is not None:
                    other, peer_cost = execute(peer, case)
                    if receipt != other:
                        raise ValueError((path, receipt, other))
                cases.append(dict(**receipt, rootbit_cu=cost, upstream_cu=peer_cost))
            rows.append(dict(path=path, status="paired" if peer is not None else "model-only",
                             rootbit_bytes=len(rootbit), rootbit_sha256=sha256(rootbit).hexdigest(),
                             upstream_bytes=len(peer) if peer is not None else None,
                             upstream_sha256=sha256(peer).hexdigest() if peer is not None else None, cases=cases))
    return rows


def save(rows, out):
    out.mkdir(parents=True, exist_ok=True)
    lines = ["### Solana Foundation signed subsets", "",
             "Distinct roles, a writable u64 counter without overflow, a one-byte-name lever toggle "
             "or read-only account validation at a fixed program ID. The Native validator allows "
             "an unsigned actor. Pinocchio requires a signature. Outcomes include exact account "
             "state, error index, fees and late rollback. Logs and full equivalence are outside "
             "scope. The counter uses one Rootbit image for both comparisons. Model-only rows "
             "have no upstream execution.", "",
             "| Upstream path | Evidence | Success | Rejected | Rootbit bytes | Upstream bytes |",
             "| --- | --- | ---: | ---: | ---: | ---: |"]
    for row in rows:
        rejected = sum(case["error"] is not None for case in row["cases"])
        lines.append(f"| {row['path']} | {row['status']} | {len(row['cases'])-rejected} | "
                     f"{rejected} | {row['rootbit_bytes']} | {row['upstream_bytes'] or '-'} |")
    (out / "foundation-pairs.json").write_text(json.dumps(dict(rows=rows), indent=2) + "\n", encoding="utf8")
    (out / "foundation-pairs.md").write_text("\n".join(lines) + "\n", encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf-dir", type=Path, help="pinned upstream ELFs under <path>/program.so")
    parser.add_argument("--allow-missing", action="store_true", help="report missing peers as model-only")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    save(run(args.elf_dir, args.allow_missing), args.out)
