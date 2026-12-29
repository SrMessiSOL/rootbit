"""Compare the two Hand callers while holding each original Lever ELF fixed."""
from hashlib import sha256
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorFieldless, TransactionErrorInstructionError

from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.ir import encode
from .paired import HERE, OPTIONS, PAYER, PROGRAM, STATE, SYSTEM, compile_example, load_peer


LEVER = Pubkey.from_bytes(bytes([101]) * 32)
CASH = 10**8


def compile_hand(variant):
    source = (HERE / f"hand_{variant}.root").read_text(encoding="utf8")
    if variant == "native":
        # One-byte Borsh strings have the low length byte 1.
        errors = {"accounts": "NotEnoughAccountKeys", "custom.18": "BorshIoError"}
        return bundle([(1, source)], errors=errors, **OPTIONS)
    # The Pinocchio wire byte is itself the name. No selector is consumed.
    return compile_program(encode(source), compact_math=True, register_alloc=True,
                           typed_ranges=True, private_spills=True, field_ranges=True)[0]


def cases(variant):
    # A byte sequence here denotes consecutive calls, each carrying one byte.
    yield "switch on", 0, b"A", None
    yield "switch off", 1, b"B", None
    yield "switch twice", 1, b"AB", None
    yield "ASCII boundaries", 0, b"\0X\x7f", None
    if variant == "native":
        yield "missing lever", 0, b"A", "NotEnoughAccountKeys"
        yield "rollback on missing lever", 1, b"AB", "NotEnoughAccountKeys"
        yield "invalid name at hand", 0, b"\xff", "BorshIoError"
        yield "rollback on invalid name", 1, b"A\xff", "BorshIoError"
    else:
        yield "invalid name at lever", 0, b"\xff", "InvalidInstructionData"
        yield "rollback on invalid name", 1, b"A\xff", "InvalidInstructionData"


def signed(variant, names, error):
    calls, payloads = [], []
    for index, byte in enumerate(names):
        name = bytes([byte])
        native = variant == "native"
        data = (pack("<I", len(name)) if native else b"") + name
        metas = [AccountMeta(STATE, False, True)]
        if index != len(names)-1 or error != "NotEnoughAccountKeys":
            metas.append(AccountMeta(LEVER, False, False))
        if index != len(names)-1 or error not in ("NotEnoughAccountKeys", "BorshIoError"):
            payloads.append(data if native else b"\x01" + name)
        calls.append(Instruction(PROGRAM, data, metas))
    tx = Transaction.new_signed_with_payer(calls, PAYER.pubkey(), [PAYER], LiteSVM().latest_blockhash())
    return tx, payloads


def replay(image, lever, tx, initial, payloads, error):
    bank = LiteSVM()
    bank.add_program(PROGRAM, image)
    bank.add_program(LEVER, lever)
    fee = PAYER.pubkey()
    bank.set_account(fee, Account(CASH, b"", SYSTEM))
    bank.set_account(STATE, Account(CASH, bytes([initial]), LEVER))
    keys = tx.message.account_keys
    after = {key: bank.get_account(key) for key in {*keys, LEVER}}
    result = bank.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    meta = result.meta() if failed else result
    actual = result.err() if failed else None
    last = len(tx.message.instructions) - 1
    expected = TransactionErrorInstructionError(last, getattr(InstructionErrorFieldless, error)) if error else None
    if actual != expected or meta.fee() != 5000 or meta.compute_units_consumed() <= 0:
        raise ValueError(("unexpected Hand result", actual, expected, meta.fee()))
    after[fee] = Account(CASH-meta.fee(), b"", SYSTEM)
    if not failed:
        after[STATE] = Account(CASH, bytes([initial ^ (len(payloads) % 2)]), LEVER)
    for key, expected_account in after.items():
        if bank.get_account(key) != expected_account:
            raise ValueError(("unexpected Hand account", key))
    trace = []
    for outer, group in enumerate(meta.inner_instructions()):
        for item in group:
            ix = item.instruction()
            trace.append((outer, item.stack_height(), keys[ix.program_id_index],
                          tuple(keys[i] for i in ix.accounts), bytes(ix.data)))
    if trace != [(i, 2, LEVER, (STATE,), payload) for i, payload in enumerate(payloads)]:
        raise ValueError(("unexpected Lever CPI", trace, payloads))
    return dict(error=error, error_index=last if failed else None, fee=meta.fee(),
                initial=initial, final=after[STATE].data[0], cpis=len(trace),
                cpi_data=[entry[-1].hex() for entry in trace],
                tx_sha256=sha256(bytes(tx)).hexdigest()), meta.compute_units_consumed()


def run(elf_dir=None, allow_missing=False):
    rows = []
    for variant in ("native", "pinocchio"):
        base = f"basics/cross-program-invocation/{variant}/programs/"
        path, dependency = base + "hand", base + "lever"
        peer = load_peer(elf_dir, path, allow_missing)
        lever = load_peer(elf_dir, dependency, allow_missing)
        origin = "upstream" if lever is not None else "rootbit-model"
        if lever is None:
            # Standalone smoke tests exercise the existing toggle model only.
            # Never report a paired comparison with a substituted dependency.
            peer = None
            lever = compile_example("lever", variant)
        image = compile_hand(variant)
        receipts = []
        for name, initial, names, error in cases(variant):
            tx, payloads = signed(variant, names, error)
            receipt, cost = replay(image, lever, tx, initial, payloads, error)
            peer_cost = None
            if peer is not None:
                other, peer_cost = replay(peer, lever, tx, initial, payloads, error)
                if receipt != other:
                    raise ValueError((path, name, receipt, other))
            receipts.append(dict(name=name, **receipt, rootbit_cu=cost, upstream_cu=peer_cost))
        rows.append(dict(path=path, status="paired" if peer is not None else "model-only",
                         rootbit_bytes=len(image), rootbit_sha256=sha256(image).hexdigest(),
                         upstream_bytes=len(peer) if peer is not None else None,
                         upstream_sha256=sha256(peer).hexdigest() if peer is not None else None,
                         dependency_path=dependency, dependency_origin=origin,
                         dependency_sha256=sha256(lever).hexdigest(), dependency_bytes=len(lever),
                         cases=receipts))
    return rows


def sweep(elf_dir):
    """All one-byte names. The initial bit alternates independently of validity."""
    if elf_dir is None:
        raise ValueError("name sweep requires original ELFs")
    counts = {}
    for variant in ("native", "pinocchio"):
        base = f"basics/cross-program-invocation/{variant}/programs/"
        path = base + "hand"
        peer = load_peer(elf_dir, path, False)
        lever = load_peer(elf_dir, base + "lever", False)
        image = compile_hand(variant)
        counts[path] = dict(lower=0, equal=0, higher=0)
        invalid = "BorshIoError" if variant == "native" else "InvalidInstructionData"
        for byte in range(256):
            error = None if byte < 128 else invalid
            tx, payloads = signed(variant, bytes([byte]), error)
            args = (lever, tx, byte % 2, payloads, error)
            receipt, cost = replay(image, *args)
            other, peer_cost = replay(peer, *args)
            if receipt != other:
                raise ValueError((path, byte, receipt, other))
            counts[path]["lower" if cost < peer_cost else "higher" if cost > peer_cost else "equal"] += 1
    return counts
