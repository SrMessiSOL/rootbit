"""Replay a signed equipment certification lifecycle on two linked builds."""
import json
from struct import pack

from rb.dispatch import bundle
from tools.check_bundle import check_bundle


CERTIFY = """program certify
checked integers
input tag:u8 valid:u64
account cert mut owned inspector:pubkey days:u64
account authority signer
require authority.key == cert.inspector else 70
cert.days = valid
accept
"""
BOOK = """program shift
checked integers
input tag:u8 days:u64
account equipment mut owned operator:pubkey bookings:u64 checks:u64 units:opaque64
account worker signer
account certificates remaining lookup 8
require worker.key == equipment.operator else 71
require days > 0 else 72
for i in 0..2
    lookup row = certificates[load_key(equipment, 48 + 32 * i)] size 40 else 73
        require load64(row, 32) >= days else 74
        equipment.checks = equipment.checks + 1
    endlookup
done
equipment.bookings = equipment.bookings + 1
accept
"""
ROUTES = [(1, CERTIFY), (2, BOOK)]
# 'set' addresses one of two certificates. 'book' uses the supplied order.
HISTORY = [
    [("book", 1, (1, 0))],
    [("set", 0, 3), ("set", 1, 2)],
    [("book", 2, (1, 0))],
    [("set", 0, 5), ("book", 3, (0, 1))],
    [("book", 2, (0,))],
    [("set", 1, 0)],
    [("book", 1, (1, 0))],
    [("set", 1, 4), ("book", 3, (1, 0))],
    [("book", 1, (0, 1)), ("book", 0, ())],
    [("book", 1, (0, 1))],
]


def transition(state, actions):
    # The immutable input is the rollback snapshot for the whole transaction.
    (a, b), bookings, checks = state
    valid = [a, b]
    for i, (kind, x, y) in enumerate(actions):
        if kind == "set":
            valid[x] = y
            continue
        if not x:
            return state, (i, 72)
        for key in (0, 1):
            if key not in y:
                return state, (i, 73)
            if valid[key] < x:
                return state, (i, 74)
        bookings += 1
        checks += 2
    return (tuple(valid), bookings, checks), None


def replay(image):
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata

    vm = LiteSVM()
    program, equipment, first, second = [Pubkey.from_bytes(bytes([i])*32) for i in range(81, 85)]
    inspector, operator = (Keypair.from_seed(bytes([i])*32) for i in (85, 86))
    keys = [first, second]
    vm.add_program(program, image)
    vm.airdrop(operator.pubkey(), 10**9)

    def accounts(state):
        valid, bookings, checks = state
        body = bytes(operator.pubkey()) + pack("<QQ", bookings, checks) + bytes(first) + bytes(second)
        records = {equipment: Account(10**8, body, program)}
        for k, days in zip(keys, valid, strict=True):
            data = bytes(inspector.pubkey()) + pack("<Q", days)
            records[k] = Account(10**8, data, program)
        return records

    state = ((0, 0), 0, 0)
    for key, account in accounts(state).items():
        vm.set_account(key, account)
    receipts = []
    for actions in HISTORY:
        signers, instructions = [operator], []
        for kind, x, y in actions:
            if kind == "set":
                if inspector not in signers:
                    signers.append(inspector)
                metas = [AccountMeta(keys[x], False, True), AccountMeta(inspector.pubkey(), True, False)]
                data = pack("<BQ", 1, y)
            else:
                metas = [AccountMeta(equipment, False, True), AccountMeta(operator.pubkey(), True, False)]
                metas.extend(AccountMeta(keys[i], False, False) for i in y)
                data = pack("<BQ", 2, x)
            instructions.append(Instruction(program, data, metas))
        state, error = transition(state, actions)
        tx = Transaction.new_signed_with_payer(instructions, operator.pubkey(), signers, vm.latest_blockhash())
        balance = vm.get_balance(operator.pubkey())
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        meta = result.meta() if failed else result
        if failed != bool(error) or (failed and
                (result.err().index != error[0] or f"Custom({error[1]})" not in str(result.err()))):
            raise AssertionError((actions, error, result))
        if balance - vm.get_balance(operator.pubkey()) != meta.fee() or any(meta.inner_instructions()):
            raise AssertionError(("unexpected fees or CPI", actions))
        for key, expected in accounts(state).items():
            if vm.get_account(key) != expected:
                raise AssertionError(("workshop state", key, actions, state))
        receipts.append(dict(error=error, fee=meta.fee(), state=state, cu=meta.compute_units_consumed()))
        vm.expire_blockhash()
    return receipts


def measure():
    profiles = {}
    for enabled in (False, True):
        opts = dict(decode_first=True, typed_ranges=enabled, register_alloc=enabled)
        binary = bundle(ROUTES, **opts)
        proof = check_bundle(ROUTES, binary, reads=True, **opts)
        handler = proof["handlers"][1]
        if len(handler["lookups"]) != 1 or len(handler["scalar_reads"]) != 1:
            raise AssertionError("missing workshop sites")
        profiles["optimized" if enabled else "control"] = dict(
            bytes=len(binary), proof=proof, receipts=replay(binary))
    for old, new in zip(*(p["receipts"] for p in profiles.values()), strict=True):
        if dict(old, cu=new["cu"]) != new or new["cu"] > old["cu"]:
            raise AssertionError(("workshop regression", old, new))
    return dict(actions=HISTORY, **profiles)


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
