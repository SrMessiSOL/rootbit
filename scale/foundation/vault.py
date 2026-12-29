"""Signed CreateNewAccount debits from the Foundation examples' rent vault."""
from hashlib import sha256

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.rent import Rent
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import (
    InstructionErrorCustom, InstructionErrorFieldless, TransactionErrorInstructionError,
    TransactionErrorInsufficientFundsForRent,
)

from rb.dispatch import bundle
from .paired import ACTOR, HERE, OPTIONS, OTHER, PAYER, PROGRAM, SYSTEM, load_peer


PATHS = {v: f"basics/pda-rent-payer/{v}/program" for v in ("native", "pinocchio")}
PREFIX = b"rent_vault"
FEE, DEST = PAYER.pubkey(), ACTOR.pubkey()
CASH = 10**8
MISSING = "NotEnoughAccountKeys"
RENT_ERROR = "InsufficientFundsForRent"


def compile_vault(variant):
    source = (HERE / f"vault_{variant}.root").read_text(encoding="utf8")
    errors = {"accounts": MISSING, "pda.vault": "InvalidSeeds", "owner.vault": "IncorrectProgramId"}
    if variant == "pinocchio":
        errors["seeds.vault"] = "InvalidSeeds"
    return bundle([(1, source)], **OPTIONS, errors=errors)


def cases(variant):
    for name in ("fresh", "alternate rent", "funded destination", "repeat", "unsigned destination",
                 "placeholder system", "exact balance"):
        yield name, None
    if variant == "pinocchio":
        yield "alternate PDA", None
    yield "missing system", MISSING
    yield "late missing system", MISSING
    yield "insufficient remaining rent", RENT_ERROR


def replay(image, variant, name, error):
    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    balance = 3 * vm.minimum_balance_for_rent_exemption(0)
    if name == "alternate rent":
        vm.set_rent(Rent(1729))
    rent = vm.minimum_balance_for_rent_exemption(0)
    vault, bump = Pubkey.find_program_address([PREFIX], PROGRAM)
    if name in ("alternate PDA", "wrong PDA"):
        vault = Pubkey.create_program_address([PREFIX, bytes([bump-1])], PROGRAM)
        if name == "alternate PDA":
            bump -= 1
    if name == "invalid bump":
        bump -= 2
    data = bytes([1, bump]) if variant == "pinocchio" else b"\x01"
    initial = {"exact balance": rent, "insufficient remaining rent": 2*rent-1,
               "insufficient balance": rent-1}.get(name, balance)
    funded = rent + 17 if name == "funded destination" else 0
    vm.set_account(FEE, Account(CASH, b"", SYSTEM))
    vm.set_account(vault, Account(initial, b"", SYSTEM if name == "wrong owner" else PROGRAM))
    if funded:
        vm.set_account(DEST, Account(funded, b"", SYSTEM))

    signed = name != "unsigned destination"
    metas = [AccountMeta(DEST, signed, name != "readonly destination"),
             AccountMeta(vault, False, name != "readonly vault"),
             AccountMeta(OTHER if name == "placeholder system" else SYSTEM, False, False)]
    call = Instruction(PROGRAM, data, metas)
    missing = Instruction(PROGRAM, data, metas[:2])
    calls = {"repeat": [call, call], "missing system": [missing],
             "late missing system": [call, missing]}.get(name, [call])
    signers = [PAYER, ACTOR] if signed else [PAYER]
    tx = Transaction.new_signed_with_payer(calls, FEE, signers, vm.latest_blockhash())
    keys = tx.message.account_keys
    after = {key: vm.get_account(key) for key in keys}
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    actual = result.err() if failed else None
    expected = index = None
    if error == RENT_ERROR:
        # A bank rejection after instruction execution names an account.
        expected = TransactionErrorInsufficientFundsForRent(keys.index(vault))
    elif error is not None:
        reason = InstructionErrorCustom(error) if isinstance(error, int) else getattr(InstructionErrorFieldless, error)
        index = len(calls)-1
        expected = TransactionErrorInstructionError(index, reason)
    if actual != expected:
        raise ValueError((variant, name, actual, expected))
    if meta.fee() != 5000 * len(signers) or any(meta.inner_instructions()) or meta.compute_units_consumed() <= 0:
        raise ValueError((variant, name, "unexpected fee, CPI or compute"))
    after[FEE] = Account(CASH-meta.fee(), b"", SYSTEM)
    debit = 0 if failed else rent * len(calls)
    if not failed:
        after[DEST] = Account(funded + debit, b"", SYSTEM)
        after[vault] = Account(initial - debit, b"", PROGRAM) if initial > debit else None
    for key, account in after.items():
        if vm.get_account(key) != account:
            raise ValueError((variant, name, "wrong final account", key))
    return dict(name=name, error=error, error_index=index, fee=meta.fee(), cpis=0,
                tx_sha256=sha256(bytes(tx)).hexdigest(), wire_bytes=len(bytes(tx)), rent=rent,
                initial_balance=initial, initial_destination=funded, debit=debit,
                rent_error_account=keys.index(vault) if error == RENT_ERROR else None), meta.compute_units_consumed()


def run(elf_dir=None, allow_missing=False):
    rows = []
    for variant, path in PATHS.items():
        image = compile_vault(variant)
        peer = load_peer(elf_dir, path, allow_missing)
        transactions = []
        for name, error in cases(variant):
            receipt, cost = replay(image, variant, name, error)
            other_cost = None
            if peer is not None:
                other, other_cost = replay(peer, variant, name, error)
                if receipt != other:
                    raise ValueError((path, receipt, other))
            transactions.append(dict(**receipt, rootbit_cu=cost, upstream_cu=other_cost))
        rows.append(dict(path=path, status="paired" if peer is not None else "model-only",
                         rootbit_bytes=len(image), rootbit_sha256=sha256(image).hexdigest(),
                         upstream_bytes=len(peer) if peer is not None else None,
                         upstream_sha256=sha256(peer).hexdigest() if peer is not None else None, cases=transactions))
    return rows


def policy_cases(elf_dir):
    """Pin all original policy probes, including the corrected invalid bump."""
    if elf_dir is None:
        raise ValueError("policy comparisons require original ELFs")
    matrix = [("wrong PDA", "InvalidSeeds", "ProgramFailedToComplete"),
              ("wrong owner", "IncorrectProgramId", "ExternalAccountLamportSpend"),
              ("readonly vault", 4, "ReadonlyLamportChange"),
              ("readonly destination", 4, "ReadonlyLamportChange"),
              ("insufficient balance", 11, "ProgramFailedToComplete")]
    rows = []
    for variant, path in PATHS.items():
        image = compile_vault(variant)
        peer = load_peer(elf_dir, path, False)
        extra = [("invalid bump", "InvalidSeeds", "InvalidSeeds")] if variant == "pinocchio" else []
        for name, root, upstream in matrix + extra:
            left, cost = replay(image, variant, name, root)
            right, other_cost = replay(peer, variant, name, upstream)
            if left.pop("error") != root or right.pop("error") != upstream or left != right:
                raise ValueError((path, name, "policy difference drift"))
            rows.append(dict(path=path, **left, rootbit_error=root, upstream_error=upstream,
                             upstream_diagnostic=None, rootbit_cu=cost, upstream_cu=other_cost))
    return rows
