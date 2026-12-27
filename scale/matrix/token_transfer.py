"""Replay a bounded TransferChecked subset against LiteSVM's classic SPL Token ELF."""
import argparse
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
from solders.token.state import Mint, TokenAccount, TokenAccountState
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import (
    InstructionErrorCustom, InstructionErrorFieldless, TransactionErrorInstructionError,
)

from rb.dispatch import bundle
from rb.language import SPL


TOKEN = Pubkey.from_string(SPL)
REFERENCE_SHA = "53e587eee80c786bcfba1450397d92179a0f01def776d19fb4ddf690d64431cc"
ROOTBIT, SOURCE, MINT, TARGET, RECEIVER, OTHER = (Pubkey.from_bytes(bytes([i])*32) for i in range(41, 47))
LIMIT = 2**64 - 1
ERRORS = {"custom.20": "InvalidAccountData", "custom.21": 1, "custom.22": 3,
          "custom.23": 18, "custom.24": 4, "custom.25": "MissingRequiredSignature", "custom.26": 14}


def cases():
    # Instruction order matters. Only the last instruction of a failing case rejects.
    yield "partial", [(4, 6)], {}, None
    yield "full", [(12, 6)], {}, None
    yield "zero", [(0, 6)], {}, None
    yield "maximum", [(LIMIT, 6)], dict(balances=(LIMIT, 0)), None
    yield "two transfers", [(4, 6), (8, 6)], {}, None
    yield "insufficient before precision", [(13, 5)], {}, 1
    yield "destination mint", [(2, 6)], dict(target_mint=OTHER), 3
    yield "supplied mint", [(2, 6)], dict(mint_key=OTHER), 3
    yield "precision", [(1, 5)], {}, 18
    yield "wrong owner", [(1, 6)], dict(wrong_owner=True), 4
    yield "missing signature", [(1, 6)], dict(signed=False), "MissingRequiredSignature"
    yield "late debit failure", [(10, 6), (3, 6)], {}, 1
    yield "late precision failure", [(10, 6), (1, 5)], {}, 18


def replay(image, calls, error, *, balances=(12, 5), target_mint=MINT, mint_key=MINT,
           wrong_owner=False, signed=True):
    vm = LiteSVM()
    pid = TOKEN if image is None else ROOTBIT
    if image is not None:
        vm.add_program(pid, image)
    payer, owner = (Keypair.from_seed(bytes([i])*32) for i in (77, 78))
    authority = owner.pubkey()
    for signer in (payer.pubkey(), authority):
        vm.set_account(signer, Account(10**9, b"", SYSTEM))
    keys = (SOURCE, mint_key, TARGET)

    def state(delta):
        def token(mint, holder, amount):
            return bytes(TokenAccount(mint, holder, amount, None, TokenAccountState.Initialized, None, 0))
        return (token(MINT, OTHER if wrong_owner else authority, balances[0] - delta),
                bytes(Mint(None, sum(balances), 6, True)),
                token(target_mint, RECEIVER, balances[1] + delta))

    for key, data in zip(keys, state(0), strict=True):
        vm.set_account(key, Account(10**8, data, pid))
    metas = [AccountMeta(k, False, k != mint_key) for k in keys] + [AccountMeta(authority, signed, False)]
    instructions = [Instruction(pid, pack("<BQB", 12, amount, decimals), metas) for amount, decimals in calls]
    tx = Transaction.new_signed_with_payer(instructions, payer.pubkey(), [payer, owner] if signed else [payer],
                                          vm.latest_blockhash())
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    actual = result.err() if failed else None
    expected = None
    if error is not None:
        cause = InstructionErrorCustom(error) if isinstance(error, int) else InstructionErrorFieldless.MissingRequiredSignature
        expected = TransactionErrorInstructionError(len(calls)-1, cause)
    if actual != expected:
        raise ValueError((str(pid), calls, actual, expected))
    meta = result.meta() if failed else result
    after = state(0 if failed else sum(amount for amount, _ in calls))
    for key, data in zip(keys, after, strict=True):
        if vm.get_account(key) != Account(10**8, data, pid):
            raise ValueError(("unexpected account", key, calls))
    if (any(meta.inner_instructions()) or vm.get_account(authority) != Account(10**9, b"", SYSTEM)
            or vm.get_balance(payer.pubkey()) != 10**9 - meta.fee()):
        raise ValueError(("unexpected effects", calls))
    return dict(state_sha256=sha256(b"".join(after)).hexdigest(), error=error,
                instruction=len(calls)-1 if failed else None, fee=meta.fee()), meta.compute_units_consumed()


def measure():
    source = Path(__file__).with_suffix(".root").read_text(encoding="utf8")
    # Compare one flag at a time. Keep the original profile visible.
    profiles = dict(standard=(True, False), compact=(True, True), accounts_first=(False, True))
    images, settings = {}, {}
    declarations, separator, _ = source.partition("require ")
    if not separator:
        raise ValueError("missing transfer rules")
    for name, (decode, compact) in profiles.items():
        options = dict(decode_first=decode, compact_math=compact, typed_ranges=True,
                       register_alloc=True, errors=ERRORS)
        image = images[name] = bundle([(12, source)], **options)
        # An independent no-op only measures the cost of the declarations
        # and dispatch together. It is never a substitute for a transfer.
        empty = bundle([(12, declarations + "accept\n")], **options)
        _, cost = replay(empty, [(0, 6)], None)
        settings[name] = dict(decode_first=decode, compact_math=compact, elf_bytes=len(image),
                              sha256=sha256(image).hexdigest(), declarations_cu=cost)
    vm = LiteSVM()
    # Resolve this fixture's upgradeable loader ProgramData to identify the actual reference.
    program = vm.get_account(TOKEN)
    if not program.executable or program.data[:4] != pack("<I", 2):
        raise ValueError("unexpected SPL Token program")
    reference = vm.get_account(Pubkey.from_bytes(program.data[4:])).data[45:]
    if not reference.startswith(b"\x7fELF") or sha256(reference).hexdigest() != REFERENCE_SHA:
        raise ValueError("unexpected SPL Token ELF, review the VM reference")
    rows = []
    for label, calls, options, error in cases():
        original, spl_cu = replay(None, calls, error, **options)
        costs = {}
        for name, image in images.items():
            local, costs[name] = replay(image, calls, error, **options)
            if original != local:
                raise ValueError(f"receipt mismatch in {label} for {name}")
        rows.append(dict(label=label, spl_cu=spl_cu, rootbit_cu=costs["standard"], profiles=costs, **original))
    return dict(solders=version("solders"), reference=str(TOKEN), reference_sha256=REFERENCE_SHA,
                builds=settings, cases=rows)


def summary(report):
    lines = ["### TransferChecked on four separate accounts", "",
             f"Signed LiteSVM replay against classic SPL Token with solders {report['solders']}. "
             "Each program owns its copy of the same mint and token bytes. Only distinct roles, "
             "initialized base layouts and one authority are in scope. Native balances, extensions, "
             "delegates and multisig are excluded. The reference implements more operations.", "",
             "All Rootbit builds use register allocation and typed ranges. The compact build adds "
             "compact arithmetic. Accounts first also changes dispatch order. Results apply to the "
             "tested messages only. The no-op keeps the account declarations and dispatch.", "",
             "| Profile | ELF bytes | No-op CU | Success CU sum | Rejected CU sum |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for name in ("SPL", *report["builds"]):
        settings = report["builds"].get(name, {})
        costs = [0, 0]
        for case in report["cases"]:
            costs[case["error"] is not None] += case["spl_cu"] if name == "SPL" else case["profiles"][name]
        lines.append(f'| {name} | {settings.get("elf_bytes", "-")} | {settings.get("declarations_cu", "-")} '
                     f'| {costs[0]} | {costs[1]} |')
    lines.extend(["", "| Case | First error | SPL CU | Standard CU | Compact CU | Accounts first CU |",
                  "| --- | --- | ---: | ---: | ---: | ---: |"])
    for row in report["cases"]:
        failure = "Success" if row["error"] is None else f'ix {row["instruction"]}, {row["error"]}'
        lines.append(f'| {row["label"]} | {failure} | {row["spl_cu"]} | {row["rootbit_cu"]} '
                     f'| {row["profiles"]["compact"]} | {row["profiles"]["accounts_first"]} |')
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    out = parser.parse_args().out
    report = measure()
    out.mkdir(parents=True, exist_ok=True)
    (out / "token-transfer.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    (out / "token-transfer.md").write_text(summary(report), encoding="utf8")
