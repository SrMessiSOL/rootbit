"""Matched messages, initial accounts and first-error expectations for both runtimes."""
from hashlib import sha256
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

from tests.test_fixed_record_vm import MAX, model

DEFECTS = dict(owner=9, length=6, readonly=4, no_account=1, extra_account=1,
               short_input=8, long_input=8, wrong_tag=8)


def cases(n):
    for tag, late, new in ((3, 17, 18), (7, 0, 1)):
        for name, slot, value in (("first", 0, 3), ("last", n-1, 8), ("past", n, late),
                                  ("max", MAX, late), ("late", 0, late), ("changed", n-1, new)):
            yield f"{tag}-{name}", [(tag, slot, value)], None
        for defect in DEFECTS:
            yield f"{tag}-{defect}", [(tag, 0, 2)], defect
        yield f"{tag}-eight", [(tag, i % n, 10+i % 4) for i in range(8)], None
    yield "overflow", [(3, 0, MAX)], None
    yield "both", [(7, 0, 21), (3, n-1, 5)], None
    yield "undo-3", [(3, n-1, 9), (7, 0, 0)], None
    yield "undo-7", [(7, 0, 19), (3, n, 17)], None
    yield "undo-new-3", [(7, 0, 6), (3, n-1, 18)], None
    yield "undo-new-7", [(3, n-1, 7), (7, 0, 1)], None


def expected(before, steps, n, version, defect):
    if defect:
        return before, (0, DEFECTS[defect])
    state = before
    for i, step in enumerate(steps):
        state, error = model(state, [step], n)
        if error:
            return before, (i, error[1])
        tag, _, value = step
        if version == 2 and (tag, value) in ((3, 18), (7, 1)):
            return before, (i, 81 if tag == 3 else 82)
    return state, None


def key(i):
    return Pubkey.from_bytes(bytes([i])*32)


def instruction(pid, step, defect):
    tag, slot, value = step
    data = pack("<BQQ" if tag == 3 else "<BQB", tag, slot, value)
    accounts = [AccountMeta(key(tag), False, defect != "readonly")]
    if defect == "no_account":
        accounts = []
    elif defect == "extra_account":
        accounts.append(AccountMeta(key(10-tag), False, False))
    elif defect == "short_input":
        data = data[:-1]
    elif defect == "long_input":
        data += b"\0"
    elif defect == "wrong_tag":
        data = b"\x2b" + data[1:]
    return Instruction(pid, data, accounts)


def replay(images, n, version):
    payer = Keypair.from_seed(bytes([105])*32)
    pid = key(103)
    base = {t: (bytes(range(1, 252)) * (size//251+1))[:size] for t, size in ((3, 8+16*n), (7, 1+17*n))}
    for name, steps, defect in cases(n):
        owners, before = {3: pid, 7: pid}, base.copy()
        first = steps[0][0]
        if defect == "owner":
            owners[first] = key(89)
        if defect == "length":
            before[first] = before[first][:-1]
        after, error = expected(before, steps, n, version, defect)
        want = TransactionErrorInstructionError(error[0], InstructionErrorCustom(error[1])) if error else None
        calls = [instruction(pid, step, defect) for step in steps]
        tx, costs = None, {}
        for profile, image in images.items():
            vm = LiteSVM()
            vm.add_program(pid, image)
            vm.airdrop(payer.pubkey(), 10**9)
            for t in before:
                vm.set_account(key(t), Account(10**9, before[t], owners[t]))
            if tx is None:
                tx = Transaction.new_signed_with_payer(calls, payer.pubkey(), [payer], vm.latest_blockhash())
            result = vm.send_transaction(tx)
            failed = isinstance(result, FailedTransactionMetadata)
            meta = result.meta() if failed else result
            actual = result.err() if failed else None
            assert actual == want, (name, profile, actual, want)
            assert not any(meta.inner_instructions()) and meta.fee() == 5000
            assert vm.get_balance(payer.pubkey()) == 10**9 - 5000
            for t in after:
                assert vm.get_account(key(t)) == Account(10**9, after[t], owners[t]), (name, profile, t)
            costs[profile] = meta.compute_units_consumed()
        yield dict(name=name, tx=sha256(bytes(tx)).hexdigest(), error=error, fee=5000, cu=costs,
                   state={t: sha256(after[t]).hexdigest() for t in after})
