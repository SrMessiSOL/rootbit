"""Reference-only acceptance cases for Lean Core selector 0 in local LiteSVM."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.system_program import create_account
from solders.token import ID as TOKEN
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import (
    InstructionErrorCustom, InstructionErrorFieldless, TransactionErrorInstructionError,
)

from scale.matrix import lean


PROGRAM = Pubkey.from_bytes(bytes([74])*32)
MINT = Pubkey.from_bytes(bytes([75])*32)
OTHER = Pubkey.from_bytes(bytes([76])*32)
SYSTEM = Pubkey.default()
SLOT = 500_000_000
BALANCE = 10**8
BAD = "InvalidAccountData"
USED = "AccountAlreadyInitialized"
WIRE = "InvalidInstructionData"
SIGN = "MissingRequiredSignature"


@dataclass(frozen=True)
class Case:
    name: str
    error: str | int | None = None
    index: int = 0
    flags: tuple = ()
    data: bytes = b"\0\0"
    seed: int = 53
    decimals: int = 6
    width: int = 80
    mint_width: int = 82
    prefund: int = 0
    cash: int = 10**9


def cases(rent):
    yield Case("dirty unused DEX")
    yield Case("freeze opt-in", flags=("freeze",), data=b"\0\1")
    yield Case("no freeze opt-in", data=b"\0\1")
    yield Case("zero decimals", seed=54, decimals=0)
    yield Case("nine decimals", seed=58, decimals=9)
    yield Case("new DEX", flags=("create",))
    yield Case("exact payer funds", cash=rent)
    yield Case("partially funded vault", prefund=rent-1)
    yield Case("fully funded vault", prefund=rent)
    yield Case("overfunded vault", prefund=rent+1)
    yield Case("payer one short", 1, cash=rent-1)
    yield Case("missing opt-in", BAD, flags=("freeze",))
    yield Case("missing flag", WIRE, data=b"\0")
    yield Case("invalid flag", WIRE, data=b"\0\2")
    yield Case("trailing byte", WIRE, data=bytes(3))
    yield Case("short DEX", BAD, width=79)
    yield Case("long DEX", BAD, width=81)
    yield Case("short mint", BAD, mint_width=81)
    yield Case("long mint", BAD, mint_width=83)
    for fault, error in (("missing", "NotEnoughAccountKeys"), ("extra", "InvalidArgument"),
                         ("unready", BAD), ("used", USED), ("foreign", "IllegalOwner"),
                         ("foreign_mint", "IllegalOwner"), ("unsigned", SIGN), ("unsigned_payer", SIGN),
                         ("locked", BAD), ("locked_payer", BAD), ("locked_vault", BAD),
                         ("wrong_vault", "InvalidSeeds"), ("wrong_token", "IllegalOwner"),
                         ("wrong_system", "IncorrectProgramId")):
        yield Case(fault, error, flags=(fault,))
    yield Case("existing token account", USED, flags=("token_account",), prefund=rent)
    yield Case("instruction before mint readiness", WIRE, flags=("unready",), data=b"\0\2")
    yield Case("owner before marker", "IllegalOwner", flags=("used", "foreign"))
    yield Case("seed before signature", "InvalidSeeds", flags=("wrong_vault", "unsigned"))
    yield Case("signature before size", SIGN, flags=("unsigned",), width=79)
    yield Case("repeat initialization", USED, 1, ("again",))
    yield Case("undo creation on mint error", BAD, 1, ("create", "unready"))
    yield Case("undo creation and SPL init", USED, 2, ("create", "again"))
    yield Case("undo fully funded init", USED, 1, ("again",), prefund=rent)


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def records(bump, decimals, allow, vault):
    dex = pack("<4s4B32s32sQ", b"PDEX", bump, decimals, allow, 0, bytes(MINT), bytes(vault), 1)
    token = bytes(MINT) + bytes(vault) + bytes(44) + b"\x01" + bytes(56)
    return dex, token


def cpis(index, payer, vault, top_up):
    steps = []
    if top_up:
        steps.append((index, SYSTEM, (payer, vault), pack("<IQ", 2, top_up)))
    return steps + [(index, SYSTEM, (vault,), pack("<IQ", 8, 165)),
                    (index, SYSTEM, (vault,), pack("<I", 1) + bytes(TOKEN)),
                    (index, TOKEN, (vault, MINT), b"\x12" + bytes(vault))]


def trace(tx, meta):
    keys = tx.message.account_keys
    observed = []
    for outer, entries in enumerate(meta.inner_instructions()):
        for entry in entries:
            ix = entry.instruction()
            require(entry.stack_height() == 2, "wrong call depth")
            observed.append((outer, keys[ix.program_id_index], tuple(keys[i] for i in ix.accounts), bytes(ix.data)))
    return observed


def digest(accounts):
    rows = [(str(key), sha256(bytes(acc)).hexdigest() if acc else None) for key, acc in accounts.items()]
    return sha256(json.dumps(sorted(rows)).encode()).hexdigest()


def execute(reference, case, rent):
    # Public, deterministic local-only signers. The payer of the transaction
    # fee is independent of the account funding the vault and any new DEX.
    wallet, funder, record = (Keypair.from_seed(bytes([i])*32) for i in (51, 52, case.seed))
    payer, dex, fee = funder.pubkey(), record.pubkey(), wallet.pubkey()
    vault, bump = Pubkey.find_program_address([b"dvlt", bytes(dex)], PROGRAM)
    flags = case.flags
    if "wrong_vault" in flags:
        vault = OTHER
    create, again = "create" in flags, "again" in flags
    vm = LiteSVM()
    vm.warp_to_slot(SLOT)
    vm.add_program(PROGRAM, reference)
    vm.airdrop(fee, 10**9)
    vm.set_account(payer, Account(case.cash, b"", SYSTEM))
    if not create:
        marker = b"PDEX" if "used" in flags else bytes(4)
        data = marker + b"q"*(case.width - 4)
        vm.set_account(dex, Account(BALANCE, data, SYSTEM if "foreign" in flags else PROGRAM))
    if case.prefund:
        acc = Account(case.prefund, b"", SYSTEM)
        if "token_account" in flags:
            acc = Account(case.prefund, records(bump, case.decimals, 0, vault)[1], TOKEN)
        vm.set_account(vault, acc)
    freeze = pack("<I", 1) + bytes(dex) if "freeze" in flags else bytes(36)
    mint = bytes(44) + bytes([case.decimals, int("unready" not in flags)]) + freeze + b"x"
    vm.set_account(MINT, Account(BALANCE, mint[:case.mint_width], PROGRAM if "foreign_mint" in flags else TOKEN))
    roles = [AccountMeta(dex, "unsigned" not in flags, "locked" not in flags),
             AccountMeta(payer, "unsigned_payer" not in flags, "locked_payer" not in flags),
             AccountMeta(MINT, False, False), AccountMeta(vault, False, "locked_vault" not in flags),
             AccountMeta(OTHER if "wrong_token" in flags else TOKEN, False, False),
             AccountMeta(OTHER if "wrong_system" in flags else SYSTEM, False, False)]
    if "missing" in flags:
        roles.pop()
    if "extra" in flags:
        roles.append(AccountMeta(fee, True, True))
    init = Instruction(PROGRAM, case.data, roles)
    calls = []
    if create:
        calls.append(create_account(dict(from_pubkey=payer, to_pubkey=dex, lamports=BALANCE, space=80, owner=PROGRAM)))
    calls.extend([init] * (1 + int(again)))
    signers = [wallet] + [k for k, role in zip((record, funder), roles[:2], strict=True) if role.is_signer]
    tx = Transaction.new_signed_with_payer(calls, fee, signers, vm.latest_blockhash())
    before = {k: vm.get_account(k) for k in tx.message.account_keys}
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    expected = None
    if case.error is not None:
        reason = (InstructionErrorCustom(case.error) if isinstance(case.error, int)
                  else getattr(InstructionErrorFieldless, case.error))
        expected = TransactionErrorInstructionError(case.index, reason)
    actual = result.err() if failed else None
    require(expected == actual, (case.name, actual, expected))
    require(meta.fee() == 5000 * len(signers), (case.name, "unexpected fee"))
    top_up = max(0, rent-case.prefund)
    after = dict(before)
    after[fee] = Account(10**9-meta.fee(), b"", SYSTEM)
    if not failed:
        dex_data, token = records(bump, case.decimals, case.data[1], vault)
        after[dex] = Account(BALANCE, dex_data, PROGRAM)
        after[vault] = Account(case.prefund+top_up, token, TOKEN)
        paid = case.cash-top_up-BALANCE*int(create)
        after[payer] = Account(paid, b"", SYSTEM) if paid else None
    for k, acc in after.items():
        require(vm.get_account(k) == acc, (case.name, "account mismatch", str(k)))
    completed = not failed or again
    calls = cpis(int(create), payer, vault, top_up)
    inner = trace(tx, meta)
    wanted = calls if completed else calls[:1] if case.error == 1 else []
    require(inner == wanted, (case.name, "wrong CPI sequence"))
    events = [s for s in meta.logs() if s.startswith("Program log:")]
    expected_events = [f"Program log: 0x0, {SLOT:#x}, 0x0, 0x0, 0x0"] if completed else []
    require(events == expected_events and not meta.return_data().data, (case.name, "unexpected event or data"))
    return dict(name=case.name, fee=meta.fee(), cu=meta.compute_units_consumed(), error=case.error,
                index=case.index if failed else None, vault=str(vault), events=events,
                calls=[dict(index=i, program=str(p), accounts=list(map(str, keys)), data=data.hex())
                       for i, p, keys, data in inner],
                before=digest(before), after=digest(after), tx_sha256=sha256(bytes(tx)).hexdigest())


def measure(port):
    lean.check_port(port)
    reference = (port / "lean_core/fixtures/core-54c7ebe.elf").read_bytes()
    require(sha256(reference).hexdigest() == lean.LEAN_SHA, "unexpected reference ELF")
    rent = LiteSVM().minimum_balance_for_rent_exemption(165)
    rows = [execute(reference, case, rent) for case in cases(rent)]
    require(len({(r["before"], r["tx_sha256"]) for r in rows}) == len(rows), "duplicate InitDex case")
    lean.check_port(port)
    return dict(core=lean.CORE, port=lean.PORT, reference=lean.LEAN_SHA, selector=0,
                reference_only=True, vault_rent=rent, cases=rows)


def summary(report):
    rows = report["cases"]
    success = sum(r["error"] is None for r in rows)
    late = sum(bool(r["index"]) for r in rows)
    return ("### InitDex acceptance on the Lean reference only\n\n"
            f'{success} commits and {len(rows)-success} rejections including {late} late rollbacks. '
            "Checked the DEX and SPL vault bytes, ordered CPI, event, fees and account state. "
            "Rootbit support for selector 0 remains open. These cases are outside all scores.\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.resolve().is_relative_to(args.port.resolve()):
        raise SystemExit("keep output outside the pinned checkout")
    result = measure(args.port.resolve())
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "lean-init.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf8")
    (args.out / "lean-init.md").write_text(summary(result), encoding="utf8")
