import importlib.util
import json
import unittest
from dataclasses import replace

from experiments.contracts.actions import Access, Action, Function, Param, Role, Struct, build

record = Struct("Record", (("balance", "i128"),))
double = Function("double", (Param("x", "i128"),), "i128", "x + x")
action = Action("move", 9, (Role("state", Access.WRITE, layout=record),), (), """
    let old: i128 = state.balance
    state.balance = 0
    let new: i128 = double(old)
    state.balance = new""", (double,))


class Bindings(unittest.TestCase):
    def test_reject(self):
        for body in ("let old: i128 = missing", "let old: i128 = 1\nold = 2",
                     "let old: i128 = 1\nlet old: i128 = 2", "let state: i128 = 1",
                     "state.balance = double()", "state.balance = double(u8(1))"):
            with self.assertRaises(ValueError, msg=body):
                build([replace(action, body=body)])
        for invalid in ("state.balance", "double(x)", "u64(x)"):
            with self.assertRaises(ValueError):
                build([replace(action, functions=(replace(double, expression=invalid),))])
        other = Struct("Record", (("balance", "u8"),))
        with self.assertRaisesRegex(ValueError, "conflicting"):
            build([action, replace(action, name="other", tag=10, roles=(Role("state", layout=other),))])

    @unittest.skipUnless(importlib.util.find_spec("solders"), "needs solders")
    def test_snapshot_and_unused_argument(self):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        ignore = replace(double, name="ignore", expression="0")
        probe = replace(action, name="probe", tag=10, functions=(ignore,),
                        body="state.balance = ignore(state.balance / 0)")
        elf, abi = build([action, probe])
        self.assertEqual(abi["operations"][0]["size"], 1)
        vm = LiteSVM().with_transaction_history(0)
        pid, state = Pubkey.new_unique(), Pubkey.new_unique()
        vm.add_program(pid, elf)
        payer = Keypair()
        vm.airdrop(payer.pubkey(), 10**9)
        for tag, value, error in [(9, -2**90, None), (9, 2**126, 11), (10, 12, 12)]:
            vm.set_account(state, Account(10**7, value.to_bytes(16, "little", signed=True), pid))
            ix = Instruction(pid, bytes([tag]), [AccountMeta(state, False, True)])
            tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
            result = vm.send_transaction(tx)
            actual = json.loads(result.err().to_json()) if isinstance(result, FailedTransactionMetadata) else None
            self.assertEqual(actual, [0, error] if error else None)
            self.assertEqual(int.from_bytes(vm.get_account(state).data, "little", signed=True),
                             value if error else value * 2)
