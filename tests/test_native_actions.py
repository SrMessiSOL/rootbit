import importlib.util
import itertools
import json
import unittest

from experiments.contracts.actions import Action, Access, Param, Role, build
from experiments.contracts.integers import TYPES
from test_action_integers import vectors, outcome


def action(kind, name, tag, body, dst=None, access=Access.WRITE):
    return Action(name, tag, (Role("state", access, layout="value:" + (dst or kind)),),
                  (Param("x", kind), Param("y", kind)), body)


def encode(kind, x):
    t = TYPES[kind]
    return x.to_bytes(t.bits // 8, "little", signed=t.signed)


class NativeActions(unittest.TestCase):
    def test_reject(self):
        for rhs in ("i64(x)", "x + i64(y)", "missing", "state.key", "x ** y"):
            with self.assertRaises(ValueError):
                build([action("u64", "bad", 1, "state.value = " + rhs)])
        with self.assertRaises(ValueError):
            build([action("u64", "bad", 1, "state.value = x", access=Access.READ)])

    @unittest.skipUnless(importlib.util.find_spec("solders"), "needs solders")
    def test_native(self):
        for optimize in (False, True):
            with self.subTest(optimize=optimize):
                self.execute(optimize)

    def execute(self, optimize):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        for kind, rows in itertools.groupby(vectors(), lambda row: row[0]):
            exprs = dict(add="x + y", sub="x - y", mul="x * y", div="x / y",
                         rem="x % y", neg="-x", cmp="x", nested="(x + y) - y")
            exprs.update({t: f"{t}(x)" for t in TYPES})
            tags = {op: i for i, op in enumerate(exprs, 1)}
            actions = []
            for op, rhs in exprs.items():
                body = "state.value = " + rhs
                if op == "cmp":
                    body += "\nrequire x < y else 240"
                actions.append(action(kind, "test_" + op, tags[op], body,
                                      op if op in TYPES else kind))
            elf, _ = build(actions, optimize)
            vm = LiteSVM().with_transaction_history(0)
            pid, state = Pubkey.new_unique(), Pubkey.new_unique()
            vm.add_program(pid, elf)
            payer = Keypair()
            vm.set_account(payer.pubkey(), Account(10**9, b"", Pubkey.default()))
            extra = [(kind, "nested", 3, 2), (kind, "nested", TYPES[kind].limits[1], 1)]
            if TYPES[kind].bits == 128:
                extra += [(kind, op, 2**80 + 7, 2**20 + 3) for op in ("mul", "div", "rem")]
            for _, op, a, b in itertools.chain(rows, extra):
                dst = op if op in TYPES else kind
                result = outcome(kind, "add" if op == "nested" else op, a, b)
                status = {"overflow": 11, "zero": 12}.get(result)
                if op == "cmp" and result != "-1":
                    status = 240
                before = Account(10**7, b"\xa5" * (TYPES[dst].bits // 8), pid)
                vm.set_account(state, before)
                data = bytes([tags[op]]) + encode(kind, a) + encode(kind, b)
                ix = Instruction(pid, data, [AccountMeta(state, False, True)])
                tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
                receipt = vm.send_transaction(tx)
                err = json.loads(receipt.err().to_json()) if isinstance(receipt, FailedTransactionMetadata) else None
                case = (kind, op, a, b)
                self.assertEqual(err, [0, status] if status else None, case)
                value = a if op in ("cmp", "nested") else result
                expected = before if status else Account(10**7, encode(dst, int(value)), pid)
                self.assertEqual(vm.get_account(state), expected, case)
