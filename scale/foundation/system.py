"""Signed System CreateAccount comparisons under the original raw-byte ABI."""
from hashlib import sha256, shake_256
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.rent import Rent
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, InstructionErrorFieldless, TransactionErrorInstructionError

from rb import ir
from rb.compiler import Compiler
from rb.language import Program
from .paired import ACTOR, HERE, PAYER, PROGRAM, SYSTEM, load_peer


NEW = Keypair.from_seed(bytes([109]) * 32)
FEE, FUND, DEST = PAYER.pubkey(), ACTOR.pubkey(), NEW.pubkey()
CASH = 10**8
PATHS = ("basics/create-account/native/program", "basics/create-account/pinocchio/program")
PERMISSIONS = {"unsigned funding": 3, "unsigned destination": 3, "readonly funding": 4, "readonly destination": 4}
WRONG_SYSTEM = Pubkey.from_bytes(bytes([90]) * 32)


def check_diagnostic(meta, expected):
    """Pin only the runtime's privilege/target diagnostic, never a program log."""
    lines = [line for line in meta.logs() if line.startswith("Unknown program ")
             or (" privilege escalated" in line and not line.startswith("Program "))]
    if lines != ([expected] if expected else []):
        raise ValueError(("unexpected runtime diagnostic", expected, lines))


def _permission_diagnostic(name):
    key = FUND if name.endswith("funding") else DEST
    privilege = "signer" if name.startswith("unsigned") else "writable"
    return f"{key}'s {privilege} privilege escalated"


def compile_system():
    source = (HERE / "system_create.root").read_text(encoding="utf8")
    # No selector. All bytes contribute to the requested allocation.
    compiler = Compiler(Program(ir.encode(source)), True)
    compiler.allow_trailing_input = True
    compiler.abi_errors["missing_accounts"] = 11 << 32  # NotEnoughAccountKeys
    compiler.compact_math = compiler.typed_ranges = compiler.register_alloc = True
    compiler.private_spills = compiler.field_ranges = True
    return compiler.build()[0]


def cases():
    # The first length requiring a two-byte shortvec is 128. The largest
    # payload fitting this particular three-signature legacy message is 835.
    for n in (0, 1, 127, 128, 512, 835):
        yield f"space {n}", (bytes(i % 256 for i in range(n)),), None
    yield "same length different bytes", (b"\xff" * 512,), None
    yield "alternate rent", (bytes(range(256))*2,), None
    yield "insufficient balance", (bytes(512),), 1
    yield "already in use", (bytes(1),), 0
    yield "late duplicate", (bytes(512), b""), 0


def replay(image, name, payloads, error):
    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    if name == "alternate rent":
        vm.set_rent(Rent(1729))
    budget = 10**6 if name == "insufficient balance" else CASH
    vm.set_account(FEE, Account(CASH, b"", SYSTEM))
    vm.set_account(FUND, Account(budget, b"", SYSTEM))
    if name == "already in use":
        vm.set_account(DEST, Account(2*10**6, b"", SYSTEM))
    metas = [AccountMeta(FUND, name != "unsigned funding", name != "readonly funding"),
             AccountMeta(DEST, name != "unsigned destination", name != "readonly destination"),
             AccountMeta(SYSTEM, False, False)]
    signers = [PAYER] + [k for k, m in zip((ACTOR, NEW), metas[:2]) if m.is_signer]
    calls = [Instruction(PROGRAM, data, metas) for data in payloads]
    tx = Transaction.new_signed_with_payer(calls, FEE, signers, vm.latest_blockhash())
    if len(bytes(tx)) > 1232:
        raise ValueError("transaction exceeds wire limit")
    keys = tx.message.account_keys
    after = {key: vm.get_account(key) for key in keys}
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    actual = result.err() if failed else None
    expected = None
    if error is not None:
        reason = InstructionErrorCustom(error) if isinstance(error, int) else getattr(InstructionErrorFieldless, error)
        expected = TransactionErrorInstructionError(len(calls)-1, reason)
    if expected != actual or meta.compute_units_consumed() <= 0 or meta.fee() != len(signers)*5000:
        raise ValueError((name, expected, actual, meta.fee()))
    if name in PERMISSIONS:
        check_diagnostic(meta, _permission_diagnostic(name) if error == "PrivilegeEscalation" else None)
    minimums = [vm.minimum_balance_for_rent_exemption(len(data)) for data in payloads]
    after[FEE] = Account(CASH - meta.fee(), b"", SYSTEM)
    if not failed:
        after[FUND] = Account(budget - minimums[0], b"", SYSTEM)
        after[DEST] = Account(minimums[0], bytes(len(payloads[0])), SYSTEM)
    for key, account in after.items():
        if vm.get_account(key) != account:
            raise ValueError((name, "unexpected final account", key))
    trace = []
    for outer, group in enumerate(meta.inner_instructions()):
        for item in group:
            ix = item.instruction()
            trace.append((outer, item.stack_height(), keys[ix.program_id_index],
                          tuple(keys[i] for i in ix.accounts), bytes(ix.data)))
    expected_trace = [] if name in PERMISSIONS else [
        (i, 2, SYSTEM, (FUND, DEST), pack("<IQQ", 0, minimums[i], len(data)) + bytes(SYSTEM))
        for i, data in enumerate(payloads)]
    if trace != expected_trace:
        raise ValueError((name, "unexpected CreateAccount CPI", trace, expected_trace))
    return dict(name=name, error=error, error_index=len(calls)-1 if failed else None, fee=meta.fee(),
                tx_sha256=sha256(bytes(tx)).hexdigest(), wire_bytes=len(bytes(tx)), cpis=len(trace),
                space=[len(data) for data in payloads], rent=minimums), meta.compute_units_consumed()


def run(elf_dir=None, allow_missing=False):
    image = compile_system()
    rows = []
    for path in PATHS:
        peer = load_peer(elf_dir, path, allow_missing)
        transactions = []
        for args in cases():
            receipt, cost = replay(image, *args)
            other_cost = None
            if peer is not None:
                other, other_cost = replay(peer, *args)
                if receipt != other:
                    raise ValueError((path, receipt, other))
            transactions.append(dict(**receipt, rootbit_cu=cost, upstream_cu=other_cost))
        rows.append(dict(path=path, status="paired" if peer is not None else "model-only",
                         rootbit_bytes=len(image), rootbit_sha256=sha256(image).hexdigest(),
                         upstream_bytes=len(peer) if peer is not None else None,
                         upstream_sha256=sha256(peer).hexdigest() if peer is not None else None, cases=transactions))
    return rows


def sweep(elf_dir):
    """Repeat every fitting payload length separately from the paired totals."""
    if elf_dir is None:
        raise ValueError("length sweep requires original ELFs")
    image = compile_system()
    peers = {path: load_peer(elf_dir, path, False) for path in PATHS}
    counts = {path: dict(lower=0, equal=0, higher=0) for path in peers}
    for size in range(836):
        data = shake_256(str(size).encode()).digest(size)
        args = ("alternate rent" if size % 2 else "regular", (data,), None)
        receipt, cost = replay(image, *args)
        for path, peer in peers.items():
            other, peer_cost = replay(peer, *args)
            if receipt != other:
                raise ValueError((path, size, receipt, other))
            counts[path]["lower" if cost < peer_cost else "higher" if cost > peer_cost else "equal"] += 1
    return counts


def differences(elf_dir):
    """Rootbit rejects permission failures before issuing an invalid CPI."""
    if elf_dir is None:
        raise ValueError("permission comparisons require original ELFs")
    image = compile_system()
    rows = []
    for path in PATHS:
        peer = load_peer(elf_dir, path, False)
        for name, error in PERMISSIONS.items():
            left, cost = replay(image, name, (b"\0",), error)
            right, peer_cost = replay(peer, name, (b"\0",), "PrivilegeEscalation")
            actual, other = left.pop("error"), right.pop("error")
            if actual == other or left != right:
                raise ValueError((path, name, "permission difference drift"))
            rows.append(dict(path=path, **left, rootbit_error=actual, upstream_error=other,
                             upstream_diagnostic=_permission_diagnostic(name),
                             rootbit_cu=cost, upstream_cu=peer_cost))
    return rows


def policy_pair(path, name, image, peer, ix, signers, funded, root_error, peer_error, diagnostic):
    """One signed, rejecting transaction in independent banks for each executable."""
    fee_key = signers[0].pubkey()
    tx = Transaction.new_signed_with_payer([ix], fee_key, signers, LiteSVM().latest_blockhash())
    fee = 5000 * len(signers)
    costs = []
    for binary, error, line in ((image, root_error, None), (peer, peer_error, diagnostic)):
        vm = LiteSVM()
        vm.add_program(ix.program_id, binary)
        for key in (fee_key, *funded):
            vm.set_account(key, Account(CASH, b"", SYSTEM))
        after = {key: vm.get_account(key) for key in tx.message.account_keys}
        after[fee_key] = Account(CASH-fee, b"", SYSTEM)
        result = vm.send_transaction(tx)
        reason = InstructionErrorCustom(error) if isinstance(error, int) else getattr(InstructionErrorFieldless, error)
        expected = TransactionErrorInstructionError(0, reason)
        if not isinstance(result, FailedTransactionMetadata) or result.err() != expected:
            raise ValueError((path, name, expected, result))
        meta = result.meta()
        check_diagnostic(meta, line)
        if meta.fee() != fee or any(meta.inner_instructions()) or meta.compute_units_consumed() <= 0:
            raise ValueError((path, name, "unexpected fee, CPI or compute"))
        for key, expected_account in after.items():
            if vm.get_account(key) != expected_account:
                raise ValueError((path, name, "rollback drift", key))
        costs.append(meta.compute_units_consumed())
    return dict(path=path, name=name, rootbit_error=root_error, upstream_error=peer_error,
                upstream_diagnostic=diagnostic, error_index=0, cpis=0, fee=fee,
                tx_sha256=sha256(bytes(tx)).hexdigest(), rootbit_cu=costs[0], upstream_cu=costs[1])


def policy_cases(elf_dir):
    """Supplementary controls for account list and privilege ordering."""
    if elf_dir is None:
        raise ValueError("policy comparisons require original ELFs")
    escalation = "PrivilegeEscalation"
    missing = "NotEnoughAccountKeys"
    funding = _permission_diagnostic("unsigned funding")
    write = _permission_diagnostic("readonly funding")
    destination = _permission_diagnostic("readonly destination")
    matrix = (
        ("missing system", missing, missing, None),
        ("missing system + unsigned funding", missing, missing, None),
        ("wrong system", 5, "MissingAccount", f"Unknown program {SYSTEM}"),
        ("wrong system + unsigned funding", 3, escalation, funding),
        ("unsigned funding + readonly funding", 3, escalation, write),
        ("unsigned destination + readonly destination", 3, escalation, destination),
        ("readonly funding + unsigned destination", 4, escalation, write),
        ("unsigned funding + readonly destination", 3, escalation, funding),
    )
    image = compile_system()
    rows = []
    for path in PATHS:
        peer = load_peer(elf_dir, path, False)
        for name, root, upstream, diagnostic in matrix:
            faults = name.split(" + ")
            metas = [AccountMeta(key, f"unsigned {role}" not in faults, f"readonly {role}" not in faults)
                     for key, role in ((FUND, "funding"), (DEST, "destination"))]
            signers = [PAYER] + [k for k, m in zip((ACTOR, NEW), metas) if m.is_signer]
            if "missing system" not in faults:
                metas.append(AccountMeta(WRONG_SYSTEM if "wrong system" in faults else SYSTEM, False, False))
            ix = Instruction(PROGRAM, b"\0", metas)
            rows.append(policy_pair(path, name, image, peer, ix, signers, [FUND], root, upstream, diagnostic))
    return rows
