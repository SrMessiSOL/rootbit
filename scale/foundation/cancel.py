"""Timelock cancellation with an explicit proposal index in the Rootbit ABI."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.pubkey import Pubkey

from rb.dispatch import bundle
from .catalog import COMMIT
from .extra import CASH, CORE_ID, FUND, Case, discriminator, replay, run_examples, signed, state_hash
from .paired import HERE, OPTIONS, OTHER, STATE, SYSTEM


GROUPS = {"core": ("pinocchio",), "anchor": ("anchor",)}


def target(framework):
    if framework == "anchor":
        return ("security/timelock/anchor/programs/timelock", framework,
                Pubkey.from_string("21ocGLz9gwTrRDFHpYrBJQiEnCGsGtCHcUUPVnjPvLn8"))
    return "security/timelock/pinocchio/program", framework, CORE_ID


def build(framework, *, compact_scan=False):
    source = (HERE / f"cancel_{framework}.root").read_text(encoding="utf8")
    if framework == "anchor":
        selector = 232
        errors = {"accounts": 3005, "signer.admin": 3010, "owner.vault": 3007, "owner.proposal": 3007,
                  "size.vault": 3003, "size.proposal": 3003, "pda.proposal": "InvalidSeeds"}
    else:
        selector = 3
        errors = {"accounts": "NotEnoughAccountKeys", "signer.admin": "MissingRequiredSignature",
                  "owner.vault": "IllegalOwner", "owner.proposal": "IllegalOwner",
                  "size.vault": "InvalidAccountData", "size.proposal": "InvalidAccountData",
                  "custom.16": "InvalidAccountData", "custom.18": 6, "pda.proposal": "InvalidSeeds"}
    return bundle([(selector, source)], errors=errors, compact_scan=compact_scan, **OPTIONS)


def trials(framework):
    program = target(framework)[2]
    anchor = framework == "anchor"
    tag = discriminator("global:cancel") if anchor else b"\x03"
    vault = Pubkey.find_program_address([b"vault", bytes(FUND), pack("<Q", 7)], program)[0]

    def trial(name, error=None, peer_error=None, *, fault="", indices=(5,), delay=False):
        admin = OTHER if fault == "authority" else FUND
        head = discriminator("account:Vault") if anchor else b"\x01\x01"
        if fault == "vault header":
            head = bytes(len(head))
        data = head + bytes(admin) + pack("<qQ", 60, max(indices)+1)
        accounts = {FUND: Account(CASH, b"", SYSTEM),
                    vault: Account(CASH, data, OTHER if fault == "vault owner" else program)}
        changes, calls, refund = {}, [], 0
        for i, index in enumerate(indices):
            last = i == len(indices)-1
            key = Pubkey.find_program_address([b"proposal", bytes(vault), pack("<Q", index)], program)[0]
            head = discriminator("account:Proposal") if anchor else b"\x02\x01"
            if fault == "proposal header":
                head = bytes(len(head))
            if fault == "version":
                head = b"\x02\x03"
            link = OTHER if fault == "vault link" and last else vault
            args = pack("<q", 120) + bytes(32) if delay else pack("<Q", 1500) + bytes(STATE)
            data = head + bytes(link) + pack("<qB", 3600, int(delay)) + args
            if fault == "short":
                data = data[:-1]
            amount = 3_000_000 + 19*i
            accounts[key] = Account(amount, data, OTHER if fault == "proposal owner" else program)
            changes[key] = None
            refund += amount
            metas = [AccountMeta(FUND, fault != "unsigned", True), AccountMeta(vault, False, False)]
            if fault != "missing" or not last:
                metas.append(AccountMeta(key, False, True))
            calls.append(Instruction(program, tag + pack("<Q", index), metas))
        changes[FUND] = Account(CASH + refund, b"", SYSTEM)
        return Case(name, accounts, calls, changes if error is None else {}, error, peer_error)

    yield trial("withdrawal")
    yield trial("set delay", indices=(0,), delay=True)
    yield trial("high index", indices=(2**64-2,))
    yield trial("two refunds", indices=(7, 8))
    yield trial("unsigned", 3010 if anchor else "MissingRequiredSignature", fault="unsigned")
    yield trial("wrong admin", 6007 if anchor else 17, None if anchor else "IncorrectAuthority", fault="authority")
    for role in ("vault", "proposal"):
        yield trial(f"foreign {role}", 3007 if anchor else "IllegalOwner",
                    None if anchor else "InvalidAccountOwner", fault=role+" owner")
        yield trial(f"bad {role} header", 3002 if anchor else "InvalidAccountData", fault=role+" header")
    yield trial("wrong vault", 6006 if anchor else 6, fault="vault link")
    yield trial("truncated proposal", 3003 if anchor else "InvalidAccountData", fault="short")
    yield trial("rollback wrong vault", 6006 if anchor else 6, fault="vault link", indices=(9, 10))
    yield trial("rollback missing proposal", 3005 if anchor else "NotEnoughAccountKeys",
                fault="missing", indices=(9, 10))
    if not anchor:
        yield trial("unknown version", "InvalidAccountData", fault="version")


def original(case):
    # Only the proposal index is omitted. Account roles and application state stay fixed.
    calls = [Instruction(ix.program_id, ix.data[:-8], ix.accounts) for ix in case.calls]
    error = case.peer_error if case.peer_error is not None else case.error
    return Case(case.name, case.accounts, calls, case.changes, error)


def bad_index(case):
    ix, = case.calls
    altered = ix.data[:-1] + bytes([ix.data[-1] ^ 1])
    return Case("incorrect proposal index", case.accounts,
                [Instruction(ix.program_id, altered, ix.accounts)], {}, "InvalidSeeds")


def receipt(image, trial):
    tx = signed(trial)
    cost = replay(image, trial, tx, trial.error)
    if replay(image, trial, tx, trial.error) != cost:
        raise ValueError((trial.name, "non-repeatable CU"))
    return dict(tx_sha256=sha256(bytes(tx)).hexdigest(), tx_bytes=len(bytes(tx)), cu=cost,
                error=trial.error, error_index=len(trial.calls)-1 if trial.error is not None else None,
                fee=5000*len(tx.signatures), cpis=0, input_hex=[ix.data.hex() for ix in trial.calls],
                before_sha256=state_hash(trial.accounts), after_sha256=state_hash(trial.accounts | trial.changes))


def compare(framework, peer):
    path, _, program = target(framework)
    image, compact = build(framework), build(framework, compact_scan=True)
    rows = []
    cases = list(trials(framework))
    for trial in cases:
        root = receipt(image, trial)
        fast = receipt(compact, trial)
        upstream = receipt(peer, original(trial))
        if dict(root, cu=fast["cu"]) != fast:
            raise ValueError((path, trial.name, "scan changed effects"))
        for key in ("fee", "before_sha256", "after_sha256", "error_index", "cpis"):
            if root[key] != upstream[key]:
                raise ValueError((path, trial.name, "mismatched effect", key))
        if root["tx_sha256"] == upstream["tx_sha256"] or root["tx_bytes"] - upstream["tx_bytes"] != 8*len(trial.calls):
            raise ValueError((path, trial.name, "unexpected ABI"))
        kind = "adapted success" if trial.error is None else "adapted rejection"
        bumps = [Pubkey.find_program_address([b"proposal", bytes(ix.accounts[1].pubkey), ix.data[-8:]], program)[1]
                 for ix in trial.calls if len(ix.accounts) == 3]
        rows.append(dict(name=trial.name, comparison=kind, canonical_bumps=bumps, rootbit=root, upstream=upstream,
                         compact_cu=fast["cu"], same_error=root["error"] == upstream["error"]))
    # There is no counterpart to the supplied index in the original ABI.
    probe = bad_index(cases[0])
    control, test = receipt(image, probe), receipt(compact, probe)
    if dict(control, cu=test["cu"]) != test:
        raise ValueError("unexpected scan effect on wrong index")
    return dict(path=path, program_id=str(program), upstream_bytes=len(peer),
                upstream_sha256=sha256(peer).hexdigest(), rootbit_bytes=len(image),
                rootbit_sha256=sha256(image).hexdigest(), compact_bytes=len(compact),
                compact_sha256=sha256(compact).hexdigest(), cases=rows,
                rootbit_only=[dict(name=probe.name, rootbit=control, compact_cu=test["cu"])])


def run(group, inventory, elf_dir):
    return run_examples(GROUPS[group], target, compare, inventory, elf_dir)


def save(group, rows, out):
    out.mkdir(parents=True, exist_ok=True)
    cases = [c for row in rows for c in row["cases"]]
    delta = [c["compact_cu"] - c["rootbit"]["cu"] for c in cases]
    counts = {"adapted success": sum(c["comparison"] == "adapted success" for c in cases),
              "adapted rejection": sum(c["comparison"] == "adapted rejection" for c in cases),
              "different errors": sum(not c["same_error"] for c in cases),
              "compact_lower": sum(v < 0 for v in delta), "compact_higher": sum(v > 0 for v in delta),
              "compact_equal": delta.count(0), "compact_cu_delta": sum(delta),
              "compact_bytes_delta": sum(r["compact_bytes"] - r["rootbit_bytes"] for r in rows)}
    data = dict(commit=COMMIT, group=group, counts=counts, rows=rows)
    lines = [f"### Timelock cancellation ({group})", "",
             "Adapted only. Rootbit requires an additional u64 proposal index and validates the PDA. "
             "Original and Rootbit first errors are checked against separate expectations. "
             "Wrong supplied indices run on Rootbit alone and stay outside these totals.", "",
             "| Case | Canonical bumps for present accounts | Rootbit error | Original error | CU Rootbit / compact / original |",
             "| --- | --- | --- | --- | ---: |"]
    for c in cases:
        rb, peer = c["rootbit"], c["upstream"]
        lines.append(f"| {c['name']} | {c['canonical_bumps']} | {rb['error']} | {peer['error']} | "
                     f"{rb['cu']} / {c['compact_cu']} / {peer['cu']} |")
    (out / "foundation-cancel.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
    (out / "foundation-cancel.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    print(group, counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=GROUPS, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--elf-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    save(args.group, run(args.group, args.inventory, args.elf_dir), args.out)
