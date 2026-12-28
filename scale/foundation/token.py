"""Differential token transfers against the Foundation ELFs and real SPL programs in LiteSVM."""
from hashlib import sha256
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.token.associated import get_associated_token_address
from solders.token.state import Mint, TokenAccount, TokenAccountState
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.language import SPL, SPL22
from .paired import ACTOR, HERE, OPTIONS, PAYER, PROGRAM, SYSTEM, load_peer

PATHS = {
    "native": "tokens/transfer-tokens/native/program",
    "pinocchio": "tokens/transfer-tokens/pinocchio/program",
    "guard": "tokens/token-2022/cpi-guard/pinocchio/program",
}
ATA = Pubkey.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")
MINT, RECIPIENT, OTHER = (Pubkey.from_bytes(bytes([k]) * 32) for k in (71, 72, 73))
OWNER, FUNDER = ACTOR.pubkey(), PAYER.pubkey()
SELECTOR = {"native": 3, "pinocchio": 2}


def compile_token(variant):
    source = (HERE / f"token_{variant}.root").read_text(encoding="utf8")
    if variant == "guard":
        # The original program takes no instruction bytes.
        return compile_program(ir.encode(source), compact_math=True, typed_ranges=True,
                               register_alloc=True, private_spills=True, field_ranges=True)[0]
    return bundle([(SELECTOR[variant], source)], **OPTIONS)


def vectors(variant):
    # Name, operations, initial source balance, expected error on final call, options.
    if variant == "guard":
        yield "unlocked", (1,), 7, None, {}
        yield "zero decimals", (1,), 1, None, dict(decimals=0)
        yield "two transfers", (1, 1), 2, None, dict(decimals=9)
        yield "enabled guard", (1,), 7, 42, dict(locked=True)
        yield "insufficient", (1,), 0, 1, {}
        yield "wrong authority", (1,), 3, 4, dict(wrong_owner=True)
        yield "late insufficient", (1, 1), 1, 1, {}
    else:
        yield "zero", (0,), 7, None, {}
        yield "partial", (3,), 7, None, {}
        yield "two transfers", (3, 4), 7, None, {}
        yield "high bit", (1 << 63,), 1 << 63, None, {}
        yield "insufficient", (8,), 7, 1, {}
        yield "wrong authority", (1,), 7, 4, dict(wrong_owner=True)
        yield "late insufficient", (6, 2), 7, 1, {}


def cpi_trace(meta, tx):
    keys = tx.message.account_keys
    trace = []
    for group in meta.inner_instructions():
        step = []
        for item in group:
            ix = item.instruction()
            step.append((item.stack_height(), keys[ix.program_id_index],
                         [keys[i] for i in ix.accounts], bytes(ix.data)))
        trace.append(step)
    return trace


def replay(image, variant, name, amounts, balance, error, *, locked=False, decimals=6, wrong_owner=False):
    guard = variant == "guard"
    token = Pubkey.from_string(SPL22 if guard else SPL)
    source_owner = OTHER if wrong_owner else OWNER
    src = get_associated_token_address(source_owner, MINT, token)
    dst = get_associated_token_address(RECIPIENT, MINT, token)
    vm = LiteSVM()
    vm.add_program(PROGRAM, image)

    def wallet(owner, quantity, enabled=False):
        raw = bytes(TokenAccount(MINT, owner, quantity, None, TokenAccountState.Initialized, None, 0))
        if guard:
            # SPL Token-2022 account type 2 followed by CpiGuard (11), length 1.
            raw += pack("<BHHB", 2, 11, 1, enabled)
        return Account(10**8, raw, token)

    initial = {key: Account(10**9, b"", SYSTEM) for key in (OWNER, FUNDER, RECIPIENT)}
    initial[MINT] = Account(10**8, bytes(Mint(None, balance + 5, decimals, True)), token)
    initial[src], initial[dst] = wallet(source_owner, balance, locked), wallet(RECIPIENT, 5)
    for key, account in initial.items():
        vm.set_account(key, account)
    roles = ([src, MINT, dst, OWNER, token] if guard else
             [MINT, src, dst, OWNER, RECIPIENT, FUNDER, SYSTEM, token, ATA])
    metas = [AccountMeta(key, key in (OWNER, FUNDER), key in (src, dst, FUNDER)) for key in roles]
    calls = []
    expected_cpis = []
    for quantity in amounts:
        data = b"" if guard else pack("<BQ", SELECTOR[variant], quantity)
        calls.append(Instruction(PROGRAM, data, metas))
        inner = []
        if variant == "pinocchio":
            inner.append((2, ATA, [FUNDER, dst, RECIPIENT, MINT, SYSTEM, token], b"\1"))
        if guard:
            inner.append((2, token, [src, MINT, dst, OWNER], pack("<BQB", 12, 1, decimals)))
        else:
            inner.append((2, token, [src, dst, OWNER], pack("<BQ", 3, quantity)))
        expected_cpis.append(inner)
    tx = Transaction.new_signed_with_payer(calls, FUNDER, [PAYER, ACTOR], vm.latest_blockhash())
    receipt = vm.send_transaction(tx)
    failed = isinstance(receipt, FailedTransactionMetadata)
    actual = receipt.err() if failed else None
    expected = None if error is None else TransactionErrorInstructionError(len(calls)-1, InstructionErrorCustom(error))
    if actual != expected:
        raise ValueError((variant, name, actual, expected))
    meta = receipt.meta() if failed else receipt
    trace = cpi_trace(meta, tx)
    if trace != expected_cpis:
        raise ValueError((variant, name, "CPI trace", trace, expected_cpis))
    after = initial.copy()
    if error is None:
        after[src] = wallet(source_owner, balance - sum(amounts), locked)
        after[dst] = wallet(RECIPIENT, 5 + sum(amounts))
    after[FUNDER] = Account(initial[FUNDER].lamports - meta.fee(), b"", SYSTEM)
    for key, account in after.items():
        if vm.get_account(key) != account:
            raise ValueError((variant, name, "account mismatch", key))
    if meta.compute_units_consumed() <= 0:
        raise ValueError("no token execution")
    return dict(name=name, error=error, fee=meta.fee(), tx_sha256=sha256(bytes(tx)).hexdigest(),
                cpis=sum(map(len, trace)), instructions=len(calls)), meta.compute_units_consumed()


def differences(elf_dir):
    """Pin the creation gap separately. Either implementation changing needs review."""
    path = PATHS["pinocchio"]
    if elf_dir is None:
        raise ValueError("missing-destination comparison requires the original ELF")
    peer = load_peer(elf_dir, path, False)
    token = Pubkey.from_string(SPL)
    src = get_associated_token_address(OWNER, MINT, token)
    dst = get_associated_token_address(RECIPIENT, MINT, token)
    roles = [MINT, src, dst, OWNER, RECIPIENT, FUNDER, SYSTEM, token, ATA]
    metas = [AccountMeta(k, k in (OWNER, FUNDER), k in (src, dst, FUNDER)) for k in roles]
    call = Instruction(PROGRAM, pack("<BQ", 2, 1), metas)

    def wallet(who, balance, lamports):
        data = bytes(TokenAccount(MINT, who, balance, None, TokenAccountState.Initialized, None, 0))
        return Account(lamports, data, token)

    def check_side(image, creates):
        vm = LiteSVM()
        vm.add_program(PROGRAM, image)
        accounts = {k: Account(10**9, b"", SYSTEM) for k in (OWNER, FUNDER, RECIPIENT)}
        accounts[MINT] = Account(10**8, bytes(Mint(None, 10, 6, True)), token)
        accounts[src] = wallet(OWNER, 10, 10**8)
        for key, account in accounts.items():
            vm.set_account(key, account)
        if vm.get_account(dst) is not None:
            raise ValueError("expected an absent destination")
        tx = Transaction.new_signed_with_payer([call], FUNDER, [PAYER, ACTOR], vm.latest_blockhash())
        receipt = vm.send_transaction(tx)
        failed = isinstance(receipt, FailedTransactionMetadata)
        actual = receipt.err() if failed else None
        expected = None if creates else TransactionErrorInstructionError(0, InstructionErrorCustom(6))
        if actual != expected:
            raise ValueError(("missing ATA outcome changed", actual, expected))
        meta = receipt.meta() if failed else receipt
        rent = vm.minimum_balance_for_rent_exemption(165) if creates else 0
        trace = cpi_trace(meta, tx)
        expected_calls = [
            (2, ATA, [FUNDER, dst, RECIPIENT, MINT, SYSTEM, token], b"\1"),
            (3, token, [MINT], pack("<BH", 21, 7)),
            (3, SYSTEM, [FUNDER, dst], pack("<IQQ", 0, rent, 165) + bytes(token)),
            (3, token, [dst], bytes([22])),
            (3, token, [dst, MINT], bytes([18]) + bytes(RECIPIENT)),
            (2, token, [src, dst, OWNER], pack("<BQ", 3, 1)),
        ] if creates else []
        if trace != [expected_calls] or meta.fee() != 10_000 or meta.compute_units_consumed() <= 0:
            raise ValueError(("missing ATA CPI trace, fee or compute changed", trace))
        accounts[FUNDER] = Account(10**9 - meta.fee() - rent, b"", SYSTEM)
        accounts[src] = wallet(OWNER, 9 if creates else 10, 10**8)
        accounts[dst] = wallet(RECIPIENT, 1, rent) if creates else None
        for key, expected_account in accounts.items():
            if vm.get_account(key) != expected_account:
                raise ValueError(("missing ATA account effect changed", key))
        return bytes(tx), dict(error=None if creates else 6, source_amount=9 if creates else 10,
                               destination_amount=1 if creates else None, destination_rent=rent,
                               fee=meta.fee(), cu=meta.compute_units_consumed(), cpis=len(trace[0]))

    tx, rootbit = check_side(compile_token("pinocchio"), False)
    other, upstream = check_side(peer, True)
    if tx != other:
        raise ValueError("different signed transactions for missing ATA comparison")
    return [dict(path=path, name="missing destination ATA", tx_sha256=sha256(tx).hexdigest(),
                 rootbit_error=rootbit["error"], upstream_error=upstream["error"],
                 rootbit_cu=rootbit["cu"], upstream_cu=upstream["cu"],
                 rootbit=rootbit, upstream=upstream)]


def run(elf_dir=None, allow_missing=False):
    rows = []
    for variant, path in PATHS.items():
        image = compile_token(variant)
        peer = load_peer(elf_dir, path, allow_missing)
        cases = []
        for name, amounts, balance, error, options in vectors(variant):
            args = variant, name, amounts, balance, error
            receipt, cost = replay(image, *args, **options)
            other_cost = None
            if peer is not None:
                other, other_cost = replay(peer, *args, **options)
                if receipt != other:
                    raise ValueError((path, receipt, other))
            cases.append(dict(**receipt, rootbit_cu=cost, upstream_cu=other_cost))
        rows.append(dict(path=path, status="paired" if peer is not None else "model-only",
                         rootbit_bytes=len(image), rootbit_sha256=sha256(image).hexdigest(),
                         upstream_bytes=len(peer) if peer is not None else None,
                         upstream_sha256=sha256(peer).hexdigest() if peer is not None else None, cases=cases))
    return rows
