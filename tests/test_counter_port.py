"""Replay the upstream Anchor lifecycle with fixed wire inputs and account bytes."""
import importlib.util
import os
from pathlib import Path
import unittest

from experiments.contracts.counter import program


def replay(elf, anchor):
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.system_program import ID, CreateAccountParams, create_account
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata

    pid = Pubkey.from_string("BmDHboaj1kBUoinJKKSRqKfMeRKJqQqEbUj1VgzeQe4A")
    vm = LiteSVM()
    vm.add_program(pid, elf)
    payer, counter = Keypair(), Keypair()
    key = counter.pubkey()
    vm.airdrop(payer.pubkey(), 10**9)
    signed = AccountMeta(key, True, True)
    metas = [signed]
    prefix = []
    rent = vm.minimum_balance_for_rent_exemption(16)
    if anchor:
        metas = [AccountMeta(payer.pubkey(), True, True), signed, AccountMeta(ID, False, False)]
    else:
        prefix.append(create_account(CreateAccountParams(
            from_pubkey=payer.pubkey(), to_pubkey=key, lamports=rent, space=16, owner=pid)))
    initialize = Instruction(pid, bytes.fromhex("43596457e7ac237c"), metas)
    increment = Instruction(pid, bytes.fromhex("0b12680968ae3b21"), [AccountMeta(key, False, True)])
    states = []
    for i, ixs in enumerate([prefix + [initialize], [increment], [increment]]):
        signers = [payer, counter] if i == 0 else [payer]
        tx = Transaction.new_signed_with_payer(ixs, payer.pubkey(), signers, vm.latest_blockhash())
        result = vm.send_transaction(tx)
        if isinstance(result, FailedTransactionMetadata):
            raise AssertionError((i, result))
        record = vm.get_account(key)
        if record.owner != pid or record.lamports != rent or record.executable:
            raise AssertionError(record)
        states.append(record.data)
        vm.expire_blockhash()
    # Additional boundary probe beyond the upstream successful lifecycle.
    # Both must fail and preserve the old state. Failure codes may differ.
    from solders.account import Account
    before = Account(rent, states[0][:8] + b"\xff" * 8, pid)
    vm.set_account(key, before)
    tx = Transaction.new_signed_with_payer([increment], payer.pubkey(), [payer], vm.latest_blockhash())
    result = vm.send_transaction(tx)
    if not isinstance(result, FailedTransactionMetadata) or vm.get_account(key) != before:
        raise AssertionError("overflow must preserve the counter")
    return states, result.err().to_json()


@unittest.skipUnless(importlib.util.find_spec("solders"), "needs solders")
class Counter(unittest.TestCase):
    def test_lifecycle(self):
        expected = [bytes.fromhex("ffb004f5bcfd7c19") + n.to_bytes(8, "little") for n in range(3)]
        for optimize in (False, True):
            states, error = replay(program(optimize), False)
            self.assertEqual(states, expected)
            self.assertEqual(error, "[0,11]")
        oracle = os.environ.get("ROOTBIT_ANCHOR_COUNTER_ELF")
        if oracle:
            self.assertEqual(replay(Path(oracle).read_bytes(), True)[0], expected)
