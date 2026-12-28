"""Differential token transfers against the Foundation ELFs and real SPL programs in LiteSVM."""
from hashlib import sha256
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.rent import Rent
from solders.token.associated import get_associated_token_address
from solders.token.state import Mint, TokenAccount, TokenAccountState
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import (InstructionErrorCustom, InstructionErrorFieldless,
                                        TransactionErrorInstructionError)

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
        if variant == "pinocchio":
            yield "missing destination ATA", (1,), 10, None, dict(destination="missing")
            yield "create then reuse", (1, 2), 10, None, dict(destination="missing", rent_rate=1729)
            yield "revert creation", (11,), 10, 1, dict(destination="missing", rent_rate=1729)
            yield "revert creation and first transfer", (6, 5), 10, 1, dict(destination="missing")
            yield "wrong destination owner", (1,), 10, 0, dict(destination="wrong_owner")
            yield "truncated destination", (1,), 10, "IllegalOwner", dict(destination="truncated")
            yield "uninitialized destination", (1,), 10, "IllegalOwner", dict(destination="uninitialized")
            yield "wrong destination address", (1,), 10, "InvalidSeeds", dict(destination="wrong_pda")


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


def replay(image, variant, name, amounts, balance, error, *, locked=False, decimals=6,
           wrong_owner=False, destination="existing", rent_rate=None, alias=None):
    guard = variant == "guard"
    token = Pubkey.from_string(SPL22 if guard else SPL)
    source_owner = OTHER if wrong_owner else OWNER
    src = get_associated_token_address(source_owner, MINT, token)
    dst = OTHER if destination == "wrong_pda" else get_associated_token_address(RECIPIENT, MINT, token)
    if alias:
        dst = {"source": src, "payer": FUNDER, "recipient": RECIPIENT}[alias]
    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    if rent_rate is not None:
        vm.set_rent(Rent(rent_rate))
    missing = destination == "missing"
    rejected_by_ata = destination in ("wrong_owner", "truncated", "uninitialized", "wrong_pda")
    rent = vm.minimum_balance_for_rent_exemption(165) if missing else 0

    def wallet(owner, quantity, enabled=False, *, lamports=10**8, state=TokenAccountState.Initialized):
        raw = bytes(TokenAccount(MINT, owner, quantity, None, state, None, 0))
        if guard:
            # SPL Token-2022 account type 2 followed by CpiGuard (11), length 1.
            raw += pack("<BHHB", 2, 11, 1, enabled)
        return Account(lamports, raw, token)

    initial = {key: Account(10**9, b"", SYSTEM) for key in (OWNER, FUNDER, RECIPIENT)}
    credit = 0 if missing or alias else 5
    initial[MINT] = Account(10**8, bytes(Mint(None, balance + credit, decimals, True)), token)
    initial[src] = wallet(source_owner, balance, locked)
    if not alias:
        initial[dst] = None if missing else wallet(RECIPIENT, credit)
    if destination == "wrong_owner":
        initial[dst] = Account(10**8, initial[dst].data, SYSTEM)
    elif destination == "truncated":
        initial[dst] = Account(10**8, initial[dst].data[:100], token)
    elif destination == "uninitialized":
        initial[dst] = wallet(RECIPIENT, credit, state=TokenAccountState.Uninitialized)
    for key, account in initial.items():
        if account is not None:
            vm.set_account(key, account)
        elif vm.get_account(key) is not None:
            raise ValueError("expected an absent destination")
    roles = ([src, MINT, dst, OWNER, token] if guard else
             [MINT, src, dst, OWNER, RECIPIENT, FUNDER, SYSTEM, token, ATA])
    metas = [AccountMeta(key, key in (OWNER, FUNDER), key in (src, dst, FUNDER)) for key in roles]
    calls = []
    expected_cpis = []
    for step, quantity in enumerate(amounts):
        data = b"" if guard else pack("<BQ", SELECTOR[variant], quantity)
        calls.append(Instruction(PROGRAM, data, metas))
        inner = []
        if variant == "pinocchio" and not (alias and error == 2):
            inner.append((2, ATA, [FUNDER, dst, RECIPIENT, MINT, SYSTEM, token], b"\1"))
            if step == 0 and (missing or destination == "wrong_owner"):
                inner.append((3, token, [MINT], pack("<BH", 21, 7)))
                if missing:
                    inner.extend([
                        (3, SYSTEM, [FUNDER, dst], pack("<IQQ", 0, rent, 165) + bytes(token)),
                        (3, token, [dst], bytes([22])),
                        (3, token, [dst, MINT], bytes([18]) + bytes(RECIPIENT)),
                    ])
                else:
                    # Allocation of a prefunded, nonempty system account fails.
                    inner.append((3, SYSTEM, [dst], pack("<IQ", 8, 165)))
        if guard:
            inner.append((2, token, [src, MINT, dst, OWNER], pack("<BQB", 12, 1, decimals)))
        elif not rejected_by_ata and not alias:
            inner.append((2, token, [src, dst, OWNER], pack("<BQ", 3, quantity)))
        expected_cpis.append(inner)
    tx = Transaction.new_signed_with_payer(calls, FUNDER, [PAYER, ACTOR], vm.latest_blockhash())
    receipt = vm.send_transaction(tx)
    failed = isinstance(receipt, FailedTransactionMetadata)
    actual = receipt.err() if failed else None
    expected = None
    if error is not None:
        reason = getattr(InstructionErrorFieldless, error) if isinstance(error, str) else InstructionErrorCustom(error)
        expected = TransactionErrorInstructionError(len(calls) - 1, reason)
    if actual != expected:
        raise ValueError((variant, name, actual, expected))
    meta = receipt.meta() if failed else receipt
    trace = cpi_trace(meta, tx)
    if trace != expected_cpis:
        raise ValueError((variant, name, "CPI trace", trace, expected_cpis))
    after = initial.copy()
    if error is None:
        after[src] = wallet(source_owner, balance - sum(amounts), locked)
        after[dst] = wallet(RECIPIENT, credit + sum(amounts), lamports=rent if missing else 10**8)
    paid_rent = rent if error is None else 0
    if meta.fee() != 10_000:
        raise ValueError((variant, name, "unexpected fee", meta.fee()))
    after[FUNDER] = Account(initial[FUNDER].lamports - meta.fee() - paid_rent, b"", SYSTEM)
    for key, account in after.items():
        if vm.get_account(key) != account:
            raise ValueError((variant, name, "account mismatch", key))
    if meta.compute_units_consumed() <= 0:
        raise ValueError("no token execution")
    result = dict(name=name, error=error, fee=meta.fee(), tx_sha256=sha256(bytes(tx)).hexdigest(),
                  cpis=sum(map(len, trace)), instructions=len(calls))
    if missing:
        result.update(source_amount=balance - sum(amounts) if error is None else balance,
                      destination_amount=sum(amounts) if error is None else None, destination_rent=paid_rent)
    return result, meta.compute_units_consumed()


def policy_cases(elf_dir):
    """The distinct-role ABI stops earlier than the canonical ATA PDA check."""
    if elf_dir is None:
        raise ValueError("policy comparisons require original ELFs")
    path = PATHS["pinocchio"]
    image = compile_token("pinocchio")
    peer = load_peer(elf_dir, path, False)
    rows = []
    for alias in ("source", "payer", "recipient"):
        name = "destination aliases " + alias
        args = "pinocchio", name, (1,), 10
        root, cost = replay(image, *args, 2, alias=alias)
        original, peer_cost = replay(peer, *args, "InvalidSeeds", alias=alias)
        if root["tx_sha256"] != original["tx_sha256"]:
            raise ValueError((path, name, "different signed transactions"))
        rows.append(dict(path=path, name=name, rootbit_error=root["error"], upstream_error=original["error"],
                         upstream_diagnostic=None, error_index=0, cpis=root["cpis"], upstream_cpis=original["cpis"],
                         fee=root["fee"], tx_sha256=root["tx_sha256"], rootbit_cu=cost, upstream_cu=peer_cost))
    return rows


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
