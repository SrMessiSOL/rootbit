"""Replay a bounded TransferChecked subset against LiteSVM's classic SPL Token ELF."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from struct import pack, pack_into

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
          "custom.23": 18, "custom.24": 4, "custom.25": "MissingRequiredSignature", "custom.26": 14,
          "custom.27": 17}


def baseline_cases():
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


def frozen_cases():
    yield "source frozen", [(3, 6)], dict(source_frozen=True), 17
    yield "destination frozen", [(3, 6)], dict(target_frozen=True), 17
    yield "frozen before balance", [(13, 5)], dict(source_frozen=True), 17
    yield "frozen before mint", [(1, 6)], dict(target_frozen=True, target_mint=OTHER), 17
    yield "frozen before signature", [(0, 6)], dict(target_frozen=True, signed=False), 17


def delegated_cases():
    grant = dict(allowance=6, as_delegate=True)
    yield "partial allowance", [(2, 6)], grant, None
    yield "exhaust allowance", [(6, 6)], grant, None
    yield "exhaust in two calls", [(2, 6), (4, 6)], grant, None
    yield "zero keeps allowance", [(0, 6)], grant, None
    yield "zero exhausts zero allowance", [(0, 6)], dict(grant, allowance=0), None
    yield "owner preserves both grants", [(8, 6)], dict(allowance=6, target_allowance=3), None
    yield "no grant", [(1, 6)], dict(as_delegate=True), 4
    yield "unrelated signer", [(1, 6)], dict(allowance=6, wrong_owner=True), 4
    yield "insufficient allowance", [(7, 6)], grant, 1
    yield "precision before allowance", [(7, 5)], grant, 18
    yield "signature before allowance", [(7, 6)], dict(grant, signed=False), "MissingRequiredSignature"
    yield "frozen before allowance", [(7, 6)], dict(grant, source_frozen=True), 17
    yield "late allowance failure", [(5, 6), (2, 6)], grant, 1
    yield "revoked on second call", [(6, 6), (1, 6)], grant, 4


def additional_cases():
    yield from frozen_cases()
    yield from delegated_cases()


def cases():
    yield from baseline_cases()
    yield from additional_cases()


def replay(image, calls, error, *, balances=(12, 5), target_mint=MINT, mint_key=MINT,
           wrong_owner=False, signed=True, source_frozen=False, target_frozen=False,
           allowance=None, target_allowance=None, as_delegate=False):
    vm = LiteSVM()
    pid = TOKEN if image is None else ROOTBIT
    if image is not None:
        vm.add_program(pid, image)
    payer, owner, delegate = (Keypair.from_seed(bytes([i])*32) for i in (77, 78, 79))
    actor = delegate if as_delegate else owner
    authority = actor.pubkey()
    for signer in (payer.pubkey(), authority):
        vm.set_account(signer, Account(10**9, b"", SYSTEM))
    keys = (SOURCE, mint_key, TARGET)

    def token(mint, holder, amount, frozen, grant):
        status = TokenAccountState.Frozen if frozen else TokenAccountState.Initialized
        authorized = delegate.pubkey() if grant is not None else None
        return bytes(TokenAccount(mint, holder, amount, authorized, status, None, grant or 0))

    initial = (token(MINT, OTHER if wrong_owner else owner.pubkey(), balances[0], source_frozen, allowance),
               bytes(Mint(None, sum(balances), 6, True)),
               token(target_mint, RECEIVER, balances[1], target_frozen, target_allowance))
    for key, data in zip(keys, initial, strict=True):
        vm.set_account(key, Account(10**8, data, pid))
    metas = [AccountMeta(k, False, k != mint_key) for k in keys] + [AccountMeta(authority, signed, False)]
    instructions = [Instruction(pid, pack("<BQB", 12, amount, decimals), metas) for amount, decimals in calls]
    tx = Transaction.new_signed_with_payer(instructions, payer.pubkey(), [payer, actor] if signed else [payer],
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
    # Derive expected state directly from the original byte strings. On
    # exhaustion the pinned program clears the option tag, retaining key bytes.
    after = initial
    if not failed:
        delta = sum(amount for amount, _ in calls)
        src, mint, dst = map(bytearray, initial)
        pack_into("<Q", src, 64, balances[0] - delta)
        pack_into("<Q", dst, 64, balances[1] + delta)
        if as_delegate:
            pack_into("<Q", src, 121, allowance - delta)
            if allowance == delta:
                pack_into("<I", src, 72, 0)
        after = bytes(src), bytes(mint), bytes(dst)
    for key, data in zip(keys, after, strict=True):
        if vm.get_account(key) != Account(10**8, data, pid):
            raise ValueError(("unexpected account", key, calls))
    if (any(meta.inner_instructions()) or vm.get_account(authority) != Account(10**9, b"", SYSTEM)
            or vm.get_balance(payer.pubkey()) != 10**9 - meta.fee()):
        raise ValueError(("unexpected effects", calls))
    return dict(initial_sha256=sha256(b"".join(initial)).hexdigest(),
                state_sha256=sha256(b"".join(after)).hexdigest(), error=error,
                instruction=len(calls)-1 if failed else None, fee=meta.fee()), meta.compute_units_consumed()


def measure():
    source = Path(__file__).with_suffix(".root").read_text(encoding="utf8")
    # Compare one flag at a time. Keep the original profile visible.
    profiles = dict(standard=(True, False, False), compact=(True, True, False),
                    compact_scan=(True, True, True), accounts_first=(False, True, False))
    images, settings = {}, {}
    declarations, separator, _ = source.partition("require ")
    if not separator:
        raise ValueError("missing transfer rules")
    for name, (decode, compact, scan) in profiles.items():
        options = dict(decode_first=decode, compact_math=compact, compact_scan=scan, typed_ranges=True,
                       register_alloc=True, errors=ERRORS)
        image = images[name] = bundle([(12, source)], **options)
        # An independent no-op only measures the cost of the declarations
        # and dispatch together. It is never a substitute for a transfer.
        empty = bundle([(12, declarations + "accept\n")], **options)
        _, cost = replay(empty, [(0, 6)], None)
        settings[name] = dict(decode_first=decode, compact_math=compact, compact_scan=scan, elf_bytes=len(image),
                              sha256=sha256(image).hexdigest(), declarations_cu=cost)
    if settings["compact_scan"]["elf_bytes"] >= settings["compact"]["elf_bytes"]:
        raise ValueError("expected a smaller dispatcher")
    vm = LiteSVM()
    # Resolve this fixture's upgradeable loader ProgramData to identify the actual reference.
    program = vm.get_account(TOKEN)
    if not program.executable or program.data[:4] != pack("<I", 2):
        raise ValueError("unexpected SPL Token program")
    reference = vm.get_account(Pubkey.from_bytes(program.data[4:])).data[45:]
    if not reference.startswith(b"\x7fELF") or sha256(reference).hexdigest() != REFERENCE_SHA:
        raise ValueError("unexpected SPL Token ELF, review the VM reference")
    rows = []
    for group, suite in (("baseline", baseline_cases), ("frozen", frozen_cases), ("delegated", delegated_cases)):
        for label, calls, options, error in suite():
            original, spl_cu = replay(None, calls, error, **options)
            costs = {}
            for name, image in images.items():
                local, costs[name] = replay(image, calls, error, **options)
                if original != local:
                    raise ValueError(f"receipt mismatch in {label} for {name}")
            if costs["compact"] - costs["compact_scan"] != 8 * len(calls):
                raise ValueError(f"unexpected cost for four full records in {label}")
            rows.append(dict(group=group, label=label, instructions=len(calls),
                             spl_cu=spl_cu, rootbit_cu=costs["standard"],
                             profiles=costs, **original))
    return dict(solders=version("solders"), reference=str(TOKEN), reference_sha256=REFERENCE_SHA,
                builds=settings, cases=rows)


def summary(report):
    lines = ["### TransferChecked on four separate accounts", "",
             f"Signed LiteSVM replay against classic SPL Token with solders {report['solders']}. "
             "Each program owns its copy of the same mint and token bytes. Only distinct roles, "
             "initialized or frozen base layouts and one signing owner or delegate are in scope. "
             "Grants start in account data. Exhaustion clears the delegate tag and leaves key bytes "
             "untouched. Separate Approve, Revoke, FreezeAccount and ThawAccount instructions, "
             "native balances, extensions and multisig are excluded.", "",
             "All Rootbit builds use register allocation and typed ranges. The compact build adds "
             "compact arithmetic. Compare scan and accounts first separately against compact. "
             "Only accounts first changes dispatch order. Results apply to the "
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
    lines.extend(["", "The baseline group replays the original 13 inputs on the current builds. "
                  "Group totals include rejections and second-instruction rollbacks.", "",
                  "| Group | Accepted | Rejected | SPL CU | Standard CU | Compact CU | Scan CU | Accounts first CU |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for group in ("baseline", "frozen", "delegated"):
        rows = [r for r in report["cases"] if r["group"] == group]
        accepted = sum(r["error"] is None for r in rows)
        totals = [sum(r["spl_cu"] for r in rows)]
        totals.extend(sum(r["profiles"][name] for r in rows) for name in report["builds"])
        lines.append(f"| {group} | {accepted} | {len(rows)-accepted} | " + " | ".join(map(str, totals)) + " |")
    lines.extend(["", "| Group | Case | First error | SPL CU | Standard CU | Compact CU | Scan CU | Accounts first CU |",
                  "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |"])
    for row in report["cases"]:
        failure = "Success" if row["error"] is None else f'ix {row["instruction"]}, {row["error"]}'
        costs = " | ".join(str(row["profiles"][key]) for key in report["builds"])
        lines.append(f'| {row["group"]} | {row["label"]} | {failure} | {row["spl_cu"]} | {costs} |')
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    out = parser.parse_args().out
    report = measure()
    out.mkdir(parents=True, exist_ok=True)
    (out / "token-transfer.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    (out / "token-transfer.md").write_text(summary(report), encoding="utf8")
