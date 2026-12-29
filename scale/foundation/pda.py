"""Signed page-visits PDA comparisons against pinned program-examples ELFs."""
from hashlib import sha256
from pathlib import Path
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.rent import Rent
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorFieldless, TransactionErrorInstructionError

from rb.dispatch import bundle
from .paired import OPTIONS, certify_fields, load_peer
from .system import WRONG_SYSTEM, check_diagnostic, policy_pair


HERE = Path(__file__).resolve().parent
PROGRAM = Pubkey.from_bytes(bytes([83]) * 32)
SYSTEM = Pubkey.default()
FEE, PAYER = (Keypair.from_seed(bytes([i]) * 32) for i in (84, 85))
CASH = 10**8
PREFIX = b"page_visits"
SPACE = 5
FAULT_ERRORS = {"address": "InvalidSeeds", "bump": "InvalidSeeds", "unsigned": "MissingRequiredSignature"}


def _diagnostic(fault, page):
    key = PAYER.pubkey() if fault == "unsigned" else page
    return f"{key}'s signer privilege escalated"


def compile_visits(variant, fields=None):
    routes = [(0, (HERE / f"pda_create_{variant}.root").read_text(encoding="utf8"))]
    if variant == "pinocchio":
        routes.append((1, (HERE / "pda_increment.root").read_text(encoding="utf8")))
    errors = dict(accounts="NotEnoughAccountKeys", instruction="InvalidInstructionData")
    errors.update({"pda.page": "InvalidSeeds", "signer.payer": "MissingRequiredSignature"})
    options = dict(OPTIONS, errors=errors)
    image = bundle(routes, **options)
    if fields is not None and variant == "pinocchio":
        fields.extend(certify_fields(image, routes, options, [([1], "page", "visits", 0, 4)]))
    return image


def cases(variant):
    # The native payload starts with the low byte of the little-endian count.
    # Its zero prefix selects this fixture's single creation route.
    pin = variant == "pinocchio"
    for seed, visits in ((86, 0), (87, 256), (88, 2**32 - (1 if pin else 256))):
        yield dict(name=f"create {visits}", seed=seed, visits=visits)
    yield dict(name="create alternate valid address", alternate=True)
    yield dict(name="create with changed rent", seed=90, rate=10000)
    yield dict(name="missing system", missing=True)
    yield dict(name="rollback creation", create=True, missing=True)
    if pin:
        yield dict(name="create then increment twice", create=True, increments=2, visits=41)
        yield dict(name="rollback creation and increment", create=True, increments=1, missing=True)
        yield dict(name="high count", initial=2**32-2, increments=1)
        yield dict(name="rollback increment", initial=12, increments=1, missing=True)


def execute(image, variant, name, seed=86, visits=0, increments=0, initial=None,
            missing=False, create=None, alternate=False, fault=None, rate=None, *, upstream=False):
    """On failure restore every application account even after a successful CPI."""
    user = Pubkey.from_bytes(bytes([seed]) * 32)
    page, bump = Pubkey.find_program_address([PREFIX, bytes(user)], PROGRAM)
    if alternate:
        bump -= 1
        page = Pubkey.create_program_address([PREFIX, bytes(user), bytes([bump])], PROGRAM)
    vm = LiteSVM()
    if rate is not None:
        vm.set_rent(Rent(rate))
    vm.add_program(PROGRAM, image)
    rent = vm.minimum_balance_for_rent_exemption(SPACE)
    if rate is not None and rent != (128+SPACE)*rate:
        raise ValueError("unexpected bank rent")
    fee, payer = FEE.pubkey(), PAYER.pubkey()
    for key in (fee, payer, user):
        vm.set_account(key, Account(CASH, b"", SYSTEM))
    if initial is not None:
        vm.set_account(page, Account(rent, pack("<IB", initial, bump), PROGRAM))
    if fault == "address":
        page = Pubkey.from_bytes(bytes([89]) * 32)
    data = (b"\0" if variant == "pinocchio" else b"") + pack("<IB", visits, bump ^ int(fault == "bump"))
    metas = [AccountMeta(page, False, True), AccountMeta(user, False, False),
             AccountMeta(payer, fault != "unsigned", True), AccountMeta(SYSTEM, False, False)]
    calls = []
    if create is None:
        create = initial is None and not missing
    if create:
        calls.append(Instruction(PROGRAM, data, metas))
    calls.extend(Instruction(PROGRAM, b"\1", metas[:1]) for _ in range(increments))
    if missing:
        calls.append(Instruction(PROGRAM, data, metas[:3]))
    signers = [FEE]
    if (create or missing) and fault != "unsigned":
        signers.append(PAYER)
    tx = Transaction.new_signed_with_payer(calls, fee, signers, vm.latest_blockhash())
    keys = tx.message.account_keys
    before = {key: vm.get_account(key) for key in keys}
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    actual = result.err() if failed else None
    meta = result.meta() if failed else result
    error = "NotEnoughAccountKeys" if missing else None
    if fault is not None:
        error = FAULT_ERRORS[fault]
        if upstream:
            error = "PrivilegeEscalation"
    expected = TransactionErrorInstructionError(len(calls)-1, getattr(InstructionErrorFieldless, error)) if error else None
    if actual != expected:
        raise ValueError((variant, name, actual, expected))
    if fault:
        check_diagnostic(meta, _diagnostic(fault, page) if upstream else None)
    if meta.fee() != 5000 * len(signers) or meta.compute_units_consumed() <= 0:
        raise ValueError((name, "unexpected fee or compute"))
    after = dict(before)
    after[fee] = Account(CASH-meta.fee(), b"", SYSTEM)
    if not failed:
        if create:
            after[payer] = Account(CASH-rent, b"", SYSTEM)
        # The upstream CPI creates zero-filled data. It never writes the input.
        after[page] = Account(rent, pack("<IB", (initial or 0)+increments, bump if initial is not None else 0),
                              PROGRAM)
    for key, account in after.items():
        if vm.get_account(key) != account:
            raise ValueError((variant, name, "account mismatch", str(key)))
    trace = []
    for outer, nested in enumerate(meta.inner_instructions()):
        for item in nested:
            ix = item.instruction()
            trace.append((outer, item.stack_height(), keys[ix.program_id_index],
                          tuple(keys[i] for i in ix.accounts), bytes(ix.data)))
    payload = pack("<IQQ", 0, rent, SPACE) + bytes(PROGRAM)
    if trace != ([(0, 2, SYSTEM, (payer, page), payload)] if create and fault is None else []):
        raise ValueError((variant, name, "unexpected CPI", trace))
    receipt = dict(name=name, error=error, fee=meta.fee(), tx_sha256=sha256(bytes(tx)).hexdigest(),
                   cpis=len(trace), error_index=len(calls)-1 if error else None, bump=bump, rent=rent,
                   page_sha256=sha256(bytes(after[page])).hexdigest() if after[page] else None)
    if fault and upstream:
        receipt["upstream_diagnostic"] = _diagnostic(fault, page)
    return receipt, meta.compute_units_consumed()


def differences(elf_dir):
    """Six pinned error differences. The successful and failing matches stay in run()."""
    if elf_dir is None:
        raise ValueError("PDA error comparisons require original ELFs")
    rows = []
    for variant in ("native", "pinocchio"):
        path = f"basics/program-derived-addresses/{variant}/program"
        peer = load_peer(elf_dir, path, False)
        image = compile_visits(variant)
        for fault in FAULT_ERRORS:
            left, cost = execute(image, variant, fault, fault=fault)
            right, peer_cost = execute(peer, variant, fault, fault=fault, upstream=True)
            # Each bank checked the exact first error, unchanged accounts, fee
            # and empty inner trace. Every remaining observation must match.
            error, other = left.pop("error"), right.pop("error")
            diagnostic = right.pop("upstream_diagnostic")
            if error == other or left != right:
                raise ValueError((path, fault, "PDA difference drift", error, other, left, right))
            rows.append(dict(path=path, **left, rootbit_error=error, upstream_error=other,
                             upstream_diagnostic=diagnostic,
                             rootbit_cu=cost, upstream_cu=peer_cost))
    return rows


def policy_cases(elf_dir):
    """Check list shape, target pinning, signer and writable failure order."""
    if elf_dir is None:
        raise ValueError("policy comparisons require original ELFs")
    user = Pubkey.from_bytes(bytes([86]) * 32)
    page, bump = Pubkey.find_program_address([PREFIX, bytes(user)], PROGRAM)
    other = Pubkey.from_bytes(bytes([89]) * 32)
    payer = PAYER.pubkey()
    missing = "NotEnoughAccountKeys"
    escalation = "PrivilegeEscalation"
    matrix = (
        ("missing system + unsigned", missing, missing, None),
        ("missing system + bump", missing, missing, None),
        ("wrong system", 5, "MissingAccount", f"Unknown program {SYSTEM}"),
        ("wrong system + address", 5, escalation, _diagnostic("address", other)),
        ("readonly payer", 4, escalation, f"{payer}'s writable privilege escalated"),
        ("readonly page", 4, escalation, f"{page}'s writable privilege escalated"),
        ("readonly page + unsigned", 4, escalation, _diagnostic("unsigned", page)),
        ("address + unsigned", "MissingRequiredSignature", escalation, _diagnostic("unsigned", other)),
    )
    rows = []
    for variant in ("native", "pinocchio"):
        path = f"basics/program-derived-addresses/{variant}/program"
        peer = load_peer(elf_dir, path, False)
        image = compile_visits(variant)
        for name, root, upstream, diagnostic in matrix:
            faults = name.split(" + ")
            signed = "unsigned" not in faults
            metas = [AccountMeta(other if "address" in faults else page, False, "readonly page" not in faults),
                     AccountMeta(user, False, False), AccountMeta(payer, signed, "readonly payer" not in faults)]
            if "missing system" not in faults:
                metas.append(AccountMeta(WRONG_SYSTEM if "wrong system" in faults else SYSTEM, False, False))
            data = (b"\0" if variant == "pinocchio" else b"") + pack("<IB", 0, bump ^ int("bump" in faults))
            ix = Instruction(PROGRAM, data, metas)
            signers = [FEE, PAYER] if signed else [FEE]
            rows.append(policy_pair(path, name, image, peer, ix, signers, [payer, user], root, upstream, diagnostic))
    return rows


def run(elf_dir=None, allow_missing=False, *, verify=False):
    rows = []
    for variant in ("native", "pinocchio"):
        path = f"basics/program-derived-addresses/{variant}/program"
        fields = []
        rootbit = compile_visits(variant, fields if verify else None)
        peer = load_peer(elf_dir, path, allow_missing)
        transactions = []
        for case in cases(variant):
            receipt, cost = execute(rootbit, variant, **case)
            peer_cost = None
            if peer is not None:
                other, peer_cost = execute(peer, variant, **case)
                if receipt != other:
                    raise ValueError((path, receipt, other))
            transactions.append(dict(**receipt, rootbit_cu=cost, upstream_cu=peer_cost))
        rows.append(dict(path=path, fields=fields, status="paired" if peer is not None else "model-only",
                         rootbit_bytes=len(rootbit), rootbit_sha256=sha256(rootbit).hexdigest(),
                         upstream_bytes=len(peer) if peer is not None else None,
                         upstream_sha256=sha256(peer).hexdigest() if peer is not None else None,
                         cases=transactions))
    return rows
