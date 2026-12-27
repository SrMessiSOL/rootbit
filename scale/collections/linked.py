"""Replay the same signed lending desk cases before and after scan selection."""
import json
from struct import pack
from unittest.mock import patch

from rb.dispatch import bundle
from tools.check_bundle import check_bundle


DESK = """program lending_desk
checked integers
input tag:u8 n:u64 slot:u64 at:u64
account shelf mut owned prefix used:u64 borrowers:pubkey[8]
account member signer
require n == shelf.used else 90
for i in 0..n limit 8
    require shelf.borrowers[i] != member.key else 91
done
require slot == n else 92
shelf.borrowers[slot] = member.key
require member.key == shelf.borrowers[slot] else 93
shelf.used = n + 1
store64(tail(shelf), at, slot)
accept
"""
ROUTES = [(3, DESK), (20, DESK)]
OPTIONS = dict(typed_ranges=True, register_alloc=True, outline=True, long_dispatch=True)
# count, requested slot, byte offset, duplicate index, first failure
CASES = [(n, n, 8*n, None, None) for n in range(8)] + [
    (1, 1, 8, 0, 91), (7, 7, 56, 6, 91), (7, 6, 56, 0, 91),
    (7, 6, 56, None, 92), (8, 8, 64, None, 13),
    (9, 9, 0, None, 13), (2**64-1, 0, 0, None, 13),
    (1, 1, 57, None, 13), (1, 1, 2**64-1, None, 13),
]


def replay(image, *, receipts=None):
    """Check the model and optionally retain the observed VM effects per case."""
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata

    member = Keypair.from_seed(bytes([43]) * 32)
    who = member.pubkey()
    program, shelf = [Pubkey.from_bytes(bytes([i]) * 32) for i in (41, 42)]
    accounts = [AccountMeta(shelf, False, True), AccountMeta(who, True, False)]
    units = []
    for case, (n, slot, at, duplicate, error) in enumerate(CASES):
        vm = LiteSVM()
        vm.add_program(program, image)
        vm.airdrop(who, 10**9)
        # Include partial key matches in the prefix, even a 24-byte match.
        keys = [bytes(who)[:8*(i % 4)] + bytes([i])*(32-8*(i % 4)) for i in range(8)]
        if duplicate is not None:
            keys[duplicate] = bytes(who)
        journal = b"J" * 64
        before = pack("<Q", n) + b"".join(keys) + journal
        vm.set_account(shelf, Account(10**8, before, program))
        ix = Instruction(program, pack("<BQQQ", ROUTES[case % 2][0], n, slot, at), accounts)
        tx = Transaction.new_signed_with_payer([ix], who, [member], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        if failed != (error is not None) or (failed and f"Custom({error})" not in str(result.err())):
            raise AssertionError((case, error, result))
        expected = before
        if not failed:
            keys[slot] = bytes(who)
            journal = journal[:at] + pack("<Q", slot) + journal[at+8:]
            expected = pack("<Q", n+1) + b"".join(keys) + journal
        account = vm.get_account(shelf)
        if account.data != expected:
            raise AssertionError(("account or rollback mismatch", case))
        meta = result.meta() if failed else result
        if receipts is not None:
            receipts.append((str(result.err()) if failed else None, account, vm.get_account(who),
                             meta.fee(), meta.inner_instructions(), meta.return_data()))
        units.append(meta.compute_units_consumed())
    return units


def measure():
    def run():
        image = bundle(ROUTES, **OPTIONS)
        report = check_bundle(ROUTES, image, **OPTIONS)
        return dict(bytes=len(image), proof=report, cu=replay(image))

    with patch("rb.collections.emit_key_scan", return_value=False):
        counter = run()
    pointer = run()
    if pointer["bytes"] >= counter["bytes"] or any(
            a > b for a, b in zip(pointer["cu"], counter["cu"], strict=True)):
        raise AssertionError("scan regression")
    return dict(cases=CASES, counter=counter, pointer=pointer)


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
