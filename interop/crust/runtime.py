"""A separate signed Rootbit runtime control for the encoding fixture."""
from base64 import b64decode, b64encode
from hashlib import sha256
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

from scale.foundation.paired import ACTOR, OTHER, PAYER, PROGRAM, STATE, SYSTEM


def snapshot(vm, keys):
    rows = []
    for key in keys:
        account = vm.get_account(key)
        rows.append(dict(address=str(key), owner=str(account.owner), lamports=str(account.lamports),
                         data_b64=b64encode(account.data).decode("ascii"),
                         executable=account.executable, rent_epoch=str(account.rent_epoch)))
    return rows


def run(image, cases, indices, initial, authorized, code, vectors):
    # The encoding fixture uses repeated bytes. Replace its four keys for signing.
    authority, delegate = PAYER.pubkey(), ACTOR.pubkey()
    holder = authority if authorized else delegate

    def vault(balance):
        return Account(10**8, pack("<QB", balance, 27) + bytes(holder), PROGRAM)

    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    keys = [authority, delegate, STATE, OTHER]
    state = {key: Account(10**9, b"", SYSTEM) for key in keys}
    state[STATE] = vault(initial)
    for key, account in state.items():
        vm.set_account(key, account)
    instructions = []
    for i in indices:
        metas = [AccountMeta(key, signer, writable)
                 for key, (_, _, signer, writable) in zip(keys, cases[i]["metas"], strict=True)]
        instructions.append(Instruction(PROGRAM, bytes.fromhex(cases[i]["wire"]), metas))
    tx = Transaction.new_signed_with_payer(instructions, authority, [PAYER, ACTOR], vm.latest_blockhash())
    tx.verify()
    raw = bytes(tx)
    vector = dict(id=len(vectors), instruction_cases=indices,
                  signed_tx_b64=b64encode(raw).decode("ascii"),
                  transaction_sha256=sha256(raw).hexdigest(), initial_accounts=snapshot(vm, keys))
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    expected = None if code is None else TransactionErrorInstructionError(
        len(indices) - 1, InstructionErrorCustom(code))
    observed = result.err() if failed else None
    if observed != expected:
        raise ValueError(f"cases {indices} expected {expected}, got {observed}")
    meta = result.meta() if failed else result
    if meta.fee() != 10_000 or any(meta.inner_instructions()):
        raise ValueError("unexpected fee or inner call")
    balance = initial if failed else initial - sum(int(cases[i]["args"]["amount"]) for i in indices)
    state[STATE] = vault(balance)
    state[authority] = Account(10**9 - meta.fee(), b"", SYSTEM)
    for key, account in state.items():
        if vm.get_account(key) != account:
            raise ValueError(f"cases {indices} committed state mismatch for {key}")
    vectors.append(vector)
    return dict(case_indices=indices, authorized=authorized, initial=str(initial), final=str(balance),
                fee=meta.fee(), cu=meta.compute_units_consumed(), error=code,
                failed_instruction=observed.index if failed else None,
                final_accounts=snapshot(vm, keys), inner_calls=0,
                rolled_back_prior_instruction=failed and observed.index > 0)


def replay(image, cases, *, vectors=None):
    if vectors is None:
        vectors = []
    results = [run(image, cases, [i], 2**64 - 1, True,
                   18 if int(case["args"]["amount"]) == 0 else None, vectors)
               for i, case in enumerate(cases)]
    zero, one = (next(i for i, row in enumerate(cases) if row["args"]["amount"] == amount)
                 for amount in ("0", "1"))
    # Wrong holder precedes zero amount. The second debit rolls back the first.
    results.append(run(image, cases, [zero], 0, False, 16, vectors))
    results.append(run(image, cases, [one], 0, True, 17, vectors))
    results.append(run(image, cases, [one, one], 1, True, 17, vectors))
    return results


def replay_export(image, vector, receipt):
    """Consume only exported inputs. Never rebuild or re-sign a transaction."""
    vm = LiteSVM()
    vm.add_program(PROGRAM, image)
    keys = []
    for row in vector["initial_accounts"]:
        key = Pubkey.from_string(row["address"])
        keys.append(key)
        vm.set_account(key, Account(int(row["lamports"]), b64decode(row["data_b64"], validate=True),
                                    Pubkey.from_string(row["owner"]), row["executable"], int(row["rent_epoch"])))
    raw = b64decode(vector["signed_tx_b64"], validate=True)
    tx = Transaction.from_bytes(raw)
    tx.verify()
    if (bytes(tx) != raw or tx.message.recent_blockhash != vm.latest_blockhash()
            or snapshot(vm, keys) != vector["initial_accounts"]):
        raise ValueError(f"case {vector['id']} initial state or wire mismatch")
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    expected = None if receipt["error"] is None else TransactionErrorInstructionError(
        receipt["failed_instruction"], InstructionErrorCustom(receipt["error"]))
    meta = result.meta() if failed else result
    if ((result.err() if failed else None) != expected or meta.fee() != receipt["fee"]
            or sum(map(len, meta.inner_instructions())) != receipt["inner_calls"]
            or snapshot(vm, keys) != receipt["final_accounts"]):
        raise ValueError(f"case {vector['id']} execution mismatch")
