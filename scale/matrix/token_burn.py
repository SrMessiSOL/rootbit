"""Signed three-account companion to row 22. See BURN.md for the contract."""
import argparse
from dataclasses import dataclass, field
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.system_program import ID as SYSTEM
from solders.token import ID as TOKEN
from solders.token.state import Mint, TokenAccount, TokenAccountState
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import (
    InstructionErrorCustom, InstructionErrorFieldless, TransactionErrorInstructionError,
)

from rb.dispatch import bundle
from scale.matrix.frames import updated
from scale.matrix.token_transfer import REFERENCE_SHA
from tools.check_bundle import _Layout, check_flow
from tools.check_writes import decode, entrances


ROOTBIT, SOURCE, MINT, OTHER = (Pubkey.from_bytes(bytes([i])*32) for i in range(51, 55))
LIMIT = 2**64 - 1
# Part of the compile recipe. No rewriting of either VM's result.
ERRORS = {"custom.20": "InvalidAccountData", "custom.21": 1, "custom.22": 3,
          "custom.23": 18, "custom.24": 4, "custom.25": "MissingRequiredSignature",
          "custom.26": 14, "custom.27": 17, "custom.28": "UninitializedAccount", "custom.29": 10}


@dataclass(frozen=True)
class Case:
    label: str
    amounts: tuple = (5,)
    error: int | str | None = None
    balance: int = 15
    supply: int = 20
    precision: int = 6  # Only the last instruction can request a wrong precision.
    mint: Pubkey = MINT
    status: TokenAccountState = field(default_factory=lambda: TokenAccountState.Initialized)
    live_mint: bool = True
    native: bool = False
    actor: str = "owner"
    signed: bool = True
    grant: int | None = None


def cases():
    yield Case("partial", (11,))
    yield Case("all held", (15,))
    yield Case("all supply", (15,), supply=15)
    yield Case("zero", (0,))
    yield Case("maximum", (LIMIT,), balance=LIMIT, supply=LIMIT)
    yield Case("three burns", (1, 5, 9))
    yield Case("owner keeps allowance", (12,), grant=6)
    yield Case("delegate partial", (2,), grant=6, actor="delegate")
    yield Case("delegate exhausted", (6,), grant=6, actor="delegate")
    yield Case("delegate exhausted in two calls", (2, 4), grant=6, actor="delegate")
    yield Case("delegate zero", (0,), grant=6, actor="delegate")
    yield Case("clear zero grant", (0,), grant=0, actor="delegate")
    yield Case("source uninitialized", error="UninitializedAccount", status=TokenAccountState.Uninitialized)
    yield Case("mint uninitialized before frozen", error="UninitializedAccount",
               live_mint=False, status=TokenAccountState.Frozen)
    yield Case("frozen before balance", (16,), 17, status=TokenAccountState.Frozen)
    yield Case("frozen before native", error=17, status=TokenAccountState.Frozen, native=True)
    yield Case("native before balance", (16,), 10, native=True)
    yield Case("balance before mint", (16,), 1, mint=OTHER)
    yield Case("mint before precision", error=3, mint=OTHER, precision=5)
    yield Case("precision before owner", error=18, precision=5, actor="other")
    yield Case("owner before signature", error=4, actor="other", signed=False)
    yield Case("unsigned owner", error="MissingRequiredSignature", signed=False)
    yield Case("unsigned delegate before grant", error="MissingRequiredSignature",
               actor="delegate", grant=3, signed=False)
    yield Case("unrelated authority", error=4, grant=7, actor="other")
    yield Case("no grant", error=4, actor="delegate")
    yield Case("insufficient grant", error=1, actor="delegate", grant=3)
    yield Case("late overdraw", (10, 6), 1)
    yield Case("late precision", (10, 1), 18, precision=5)
    yield Case("late allowance", (2, 4), 1, actor="delegate", grant=5)
    yield Case("late revoked authority", (2, 4, 1), 4, actor="delegate", grant=6)


def expected_state(case, before):
    """Use a whole-transaction byte delta, independent of handler code."""
    if case.error is not None:
        return before
    burned = sum(case.amounts)
    changes = dict(amount=(64, 8, case.balance - burned))
    if case.actor == "delegate":
        remaining = case.grant - burned
        changes["allowance"] = (121, 8, remaining)
        if not remaining:
            changes["delegate_tag"] = (72, 4, 0)
    return updated(before[0], **changes), updated(before[1], supply=(36, 8, case.supply - burned))


def replay(case, image):
    vm = LiteSVM()
    pid = TOKEN if image is None else ROOTBIT
    if image is None:
        if case.supply < case.balance:
            raise ValueError("inconsistent supply outside the differential contract")
        program = vm.get_account(TOKEN)
        if not program.executable or program.data[:4] != pack("<I", 2):
            raise ValueError("unexpected classic token program")
        reference = vm.get_account(Pubkey.from_bytes(program.data[4:])).data[45:]
        if sha256(reference).hexdigest() != REFERENCE_SHA:
            raise ValueError("unexpected SPL Token ELF")
    else:
        vm.add_program(ROOTBIT, image)

    payer, owner, delegate, other = (Keypair.from_seed(bytes([i])*32) for i in range(90, 94))
    actor = {"owner": owner, "delegate": delegate, "other": other}[case.actor]
    wallet = Account(10**9, b"", SYSTEM)
    vm.set_account(payer.pubkey(), wallet)
    vm.set_account(actor.pubkey(), wallet)
    token = TokenAccount(MINT, owner.pubkey(), case.balance,
                         delegate.pubkey() if case.grant is not None else None, case.status,
                         10**8 - case.balance if case.native else None, case.grant or 0, OTHER)
    before = bytes(token), bytes(Mint(OTHER, case.supply, 6, case.live_mint, OTHER))
    keys = (SOURCE, case.mint)
    for key, data in zip(keys, before, strict=True):
        vm.set_account(key, Account(10**8, data, pid))
    metas = [AccountMeta(key, False, True) for key in keys] + [AccountMeta(actor.pubkey(), case.signed, False)]
    last = len(case.amounts) - 1
    calls = [Instruction(pid, pack("<BQB", 15, qty, case.precision if i == last else 6), metas)
             for i, qty in enumerate(case.amounts)]
    tx = Transaction.new_signed_with_payer(calls, payer.pubkey(), [payer, actor] if case.signed else [payer],
                                          vm.latest_blockhash())
    outcome = vm.send_transaction(tx)
    failed = isinstance(outcome, FailedTransactionMetadata)
    actual = outcome.err() if failed else None
    expected = None
    if case.error is not None:
        cause = (InstructionErrorCustom(case.error) if isinstance(case.error, int)
                 else getattr(InstructionErrorFieldless, case.error))
        expected = TransactionErrorInstructionError(last, cause)
    if actual != expected:
        raise ValueError((case.label, pid, actual, expected))
    meta = outcome.meta() if failed else outcome
    after = expected_state(case, before)
    for key, data in zip(keys, after, strict=True):
        if vm.get_account(key) != Account(10**8, data, pid):
            raise ValueError((case.label, pid, "unmatched account", key))
    if (any(meta.inner_instructions()) or vm.get_account(actor.pubkey()) != wallet
            or vm.get_account(payer.pubkey()) != Account(10**9 - meta.fee(), b"", SYSTEM)):
        raise ValueError((case.label, pid, "unexpected effect"))
    receipt = dict(initial_sha256=sha256(b"".join(before)).hexdigest(),
                   state_sha256=sha256(b"".join(after)).hexdigest(), fee=meta.fee(),
                   first_error=str(actual) if failed else None, instruction=last if failed else None)
    return receipt, meta.compute_units_consumed(), sha256(bytes(tx)).hexdigest()


def build():
    source = Path(__file__).with_suffix(".root").read_text(encoding="utf8")
    routes = [(15, source)]
    common = dict(typed_ranges=True, compact_math=True, register_alloc=True, decode_first=True, errors=ERRORS)
    profiles = dict(control={}, scan=dict(compact_scan=True),
                    combined=dict(compact_scan=True, compact_predicates=True, signed_word=True, reuse_literals=True))
    images, builds = {}, {}
    for name, flags in profiles.items():
        options = dict(common, **flags)
        image = images[name] = bundle(routes, **options)
        trace = _Layout()
        if image != bundle(routes, _trace=trace, **options):
            raise ValueError("linked replay differs")
        code = decode(image)
        flow = check_flow(trace, code, entrances(code))
        if len(flow["handler_entries"]) != 1:
            raise ValueError("expected one handler")
        builds[name] = dict(options=options, sha256=sha256(image).hexdigest(), elf_bytes=len(image), flow=flow)
    return images, builds


def measure():
    images, builds = build()
    rows = []
    for case in cases():
        original, spl_cu, spl_tx = replay(case, None)
        costs, signatures = {}, set()
        for name, image in images.items():
            receipt, costs[name], tx = replay(case, image)
            signatures.add(tx)
            if receipt != original:
                raise ValueError((case.label, name, "receipt mismatch"))
        if len(signatures) != 1 or costs["control"] - costs["scan"] != 6 * len(case.amounts):
            raise ValueError((case.label, "changed inputs or scan cost"))
        rows.append(dict(label=case.label, instructions=len(case.amounts), error=case.error,
                         rootbit_tx_sha256=signatures.pop(), spl_tx_sha256=spl_tx,
                         spl_cu=spl_cu, profiles=costs, **original))
    # Local-only guard. The first debit and delegate consumption must roll back.
    guard = Case("local supply guard", (15,), 14, supply=14, grant=15, actor="delegate")
    for image in images.values():
        replay(guard, image)
    return dict(solders=version("solders"), reference=str(TOKEN), reference_sha256=REFERENCE_SHA,
                builds=builds, cases=rows, local_guard=guard.label)


def summary(report):
    rows = report["cases"]
    accepted = [r for r in rows if r["error"] is None]
    rejected = [r for r in rows if r["error"] is not None]
    late = sum(r["instruction"] > 0 for r in rejected)
    lines = ["### Three-account BurnChecked subset", "",
             f'Classic SPL Token in LiteSVM with solders {report["solders"]}. '
             f'{len(accepted)} successes, {len(rejected)} matching failures, including {late} late rollbacks. '
             "Only the program and account program owners vary. "
             "The mint and token account start with the same bytes across all four builds. "
             "The separate Rootbit supply guard stays outside this comparison. "
             "Full protocol parity and deployment costs are outside the scope.", "",
             "| Build | ELF bytes | Success CU | Rejection CU | Slower than SPL | Slower than control |",
             "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for name in ("SPL", *report["builds"]):
        costs = [r["spl_cu"] if name == "SPL" else r["profiles"][name] for r in rows]
        ok = sum(c for r, c in zip(rows, costs) if r["error"] is None)
        versus_spl = sum(c > r["spl_cu"] for r, c in zip(rows, costs))
        slower = sum(c > r["profiles"]["control"] for r, c in zip(rows, costs))
        size = report["builds"].get(name, {}).get("elf_bytes", "-")
        lines.append(f"| {name} | {size} | {ok} | {sum(costs)-ok} | {versus_spl} | {slower} |")
    lines.extend(["", "The control uses typed ranges, compact arithmetic and register allocation. "
                  "Scan adds compact account traversal. Combined also requests compact predicates, "
                  "signed word lowering and literal reuse.", "",
                  "| Case | First error | SPL CU | Control CU | Scan CU | Combined CU |",
                  "| --- | --- | ---: | ---: | ---: | ---: |"])
    for row in rows:
        error = "Success" if row["error"] is None else f'ix {row["instruction"]}, {row["error"]}'
        costs = " | ".join(str(row["profiles"][p]) for p in ("control", "scan", "combined"))
        lines.append(f'| {row["label"]} | {error} | {row["spl_cu"]} | {costs} |')
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    report = measure()
    out.mkdir(parents=True, exist_ok=True)
    (out / "token-burn.md").write_text(summary(report), encoding="utf8")
    (out / "token-burn.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    if (report["builds"]["combined"]["elf_bytes"] > report["builds"]["control"]["elf_bytes"]
            or any(r["profiles"]["combined"] > r["profiles"]["control"] for r in report["cases"])):
        raise SystemExit("BurnChecked regression. See token-burn.json for individual comparisons.")
