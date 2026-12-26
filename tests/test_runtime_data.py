"""VM final-data permission checks for a local journal, unrelated to SPL."""

import unittest

from rb import ir, codec, client
from rb.compiler import compile_program
from rb.language import Program
from rb.semantics import analyze

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


JOURNAL = """program journal
checked integers
input replacement:u64
account note mut owned runtime_data count:u64
let old:u64 = note.count
note.count = replacement
require replacement != 99 else 75
if replacement == 66
    note.count = old
end
accept
"""
STRICT = JOURNAL.replace("runtime_data ", "")


class Permissions(unittest.TestCase):
    def test_role_and_capability(self):
        blob, typed = ir.encode_typed(JOURNAL)
        self.assertEqual(blob[:5], ir.EXTENDED + bytes([ir.CHECKED | ir.RUNTIME_DATA]))
        self.assertTrue(typed.analysis.roles[0].runtime_data)
        self.assertFalse(analyze(STRICT).roles[0].runtime_data)
        self.assertIn("runtime_data", Program(blob).accounts["note"].flags)
        self.assertEqual(client.interface(Program(blob)), client.interface(Program(ir.encode(STRICT))))
        self.assertTrue(client.interface(Program(blob))["accounts"][0]["writable"])
        for src in (STRICT.replace("count:", "runtime_data:").replace(".count", ".runtime_data"),
                    STRICT.replace("note", "runtime_data")):
            self.assertEqual(ir.encode(src)[4], ir.CHECKED)
        ordinary_role = STRICT.replace("note", "runtime_data")
        aliased = ordinary_role.replace("let old", "account link alias runtime_data\nlet old")
        self.assertEqual(ir.encode(aliased)[4], ir.CHECKED)
        ordered = JOURNAL.replace("let old", 'pda note = ["entry"]\nvalidate_pda note\nlet old')
        combined = ir.encode(ordered)
        self.assertEqual(combined[4], ir.CHECKED | ir.ORDERED_PDAS | ir.RUNTIME_DATA)
        self.assertTrue(compile_program(combined)[0])

    def test_unmodeled_effects_fail_closed(self):
        from rb.verify import paths
        with self.assertRaisesRegex(ValueError, "runtime_data verification"):
            paths(Program(ir.encode(JOURNAL)))

    def test_reject_undeclared_capability(self):
        data = ir.encode(JOURNAL)
        strict = ir.encode(STRICT)
        for blob in (
            data[:4] + bytes([ir.CHECKED]) + data[5:],
            data[:4] + bytes([ir.RUNTIME_DATA]) + data[5:],
            data[:4] + bytes([ir.CHECKED | 128]) + data[5:],
            strict[:4] + data[4:5] + strict[5:],
            ir.MAGIC + data[5:],
        ):
            with self.subTest(blob=blob[:5]), self.assertRaises(ValueError):
                codec.decode(blob)
        with self.assertRaises(ValueError):
            ir.encode(JOURNAL.replace("checked integers\n", ""))
        with self.assertRaises(ValueError):
            Program(codec.encode(JOURNAL.replace("checked integers\n", "")))

    def test_physical_contract_rechecked(self):
        # Simulate a different checked frontend supplying physical statements.
        from unittest.mock import patch
        for extra, action in (
            ("account sink mut", "move_lamports(note, sink, 1)"),
            ("account link alias note", "note.count = replacement"),
            ('callee dest "11111111111111111111111111111111"', "invoke(dest, [write(note)], [u8(0)])"),
            ("account vault mut owned grow val:u64", "note.count = replacement"),
            ("", "prove replacement == 7"),
        ):
            physical = f"""program example
input replacement:u64
account note mut owned runtime_data count:u64
{extra}
let __rbi_marker = 0
{action}
accept"""
            with self.subTest(action=action, extra=extra):
                with patch("rb.numeric.lower", return_value=(physical, {})):
                    blob = ir.encode("placeholder")
                with self.assertRaisesRegex(ValueError, "runtime_data"):
                    Program(blob)

    def test_declaration_and_effect_rejections(self):
        for variant in (
            "owned", "mut", "mut owned grow", "mut owned prefix", "mut owned token",
            "mut owned runtime_data",
        ):
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                analyze(JOURNAL.replace("mut owned", variant))
        for decl in (
            "account copy alias note", "account items remaining readonly 5",
            "account extra prefix owned data:u64", "account sink mut fresh balance:u64",
            'callee service "11111111111111111111111111111111"',
        ):
            with self.subTest(decl=decl), self.assertRaises(ValueError):
                ir.encode(JOURNAL.replace("let old", decl + "\nlet old"))
        for statement in (
            "invoke(other, [write(note)], [u8(0)])", "close(note, fee)",
            "move_lamports(note, fee, 3)", "create_pda(note)", "close_pda(note, fee)",
            "prove replacement == 1", "note.is_writable = 1",
        ):
            with self.subTest(statement=statement), self.assertRaises(ValueError):
                compile_program(ir.encode(JOURNAL.replace("note.count = replacement", statement)))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_vm_data_and_error_priority(self):
        for optimize in (True, False):
            for source, value, writable, reason in (
                (STRICT, 5, False, "Custom(4)"),
                (STRICT, 99, False, "Custom(4)"),
                (STRICT, 12, True, None),
                (JOURNAL, 5, False, None),
                (JOURNAL, 12, False, "ReadonlyDataModified"),
                (JOURNAL, 12, True, None),
                (JOURNAL, 66, False, None),
                (JOURNAL, 99, False, "Custom(75)"),
                (JOURNAL, 99, True, "Custom(75)"),
            ):
                with self.subTest(value=value, writable=writable, optimize=optimize, reason=reason):
                    self.execute(source, optimize, value, writable, reason)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_other_guards(self):
        for changes, reason in (
            ({"source": JOURNAL.replace("owned", "signer owned")}, "Custom(3)"),
            ({"foreign": True}, "Custom(9)"),
            ({"bad_size": True}, "Custom(6)"),
            ({"second": True}, "Custom(4)"),
            ({"second": True, "alias": True}, "Custom(2)"),
        ):
            with self.subTest(**changes):
                self.execute(**changes, reason=reason)

    def execute(self, source=JOURNAL, optimize=True, value=5, writable=False,
                reason=None, foreign=False, bad_size=False, second=False, alias=False):
        if second:
            source = source.replace("let old", "account log mut owned total:u64\nlet old")
        elf = compile_program(ir.encode(source), optimize=optimize)[0]
        program, key = Pubkey.new_unique(), Pubkey.new_unique()
        owner = Pubkey.new_unique() if foreign else program
        payer = Keypair()
        vm = LiteSVM()
        vm.add_program(program, elf)
        vm.airdrop(payer.pubkey(), 10**9)
        before = Account(10**8, (5).to_bytes(7 if bad_size else 8, "little"), owner)
        vm.set_account(key, before)
        metas = [AccountMeta(key, False, writable)]
        if second:
            entry = key if alias else Pubkey.new_unique()
            vm.set_account(entry, before)
            metas.append(AccountMeta(entry, False, False))
        ix = Instruction(program, value.to_bytes(8, "little"), metas)
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        response = vm.send_transaction(tx)
        self.assertEqual(isinstance(response, FailedTransactionMetadata), reason is not None)
        if reason:
            self.assertIn(reason, str(response.err()))
        expected = before if reason or value == 66 else Account(10**8, value.to_bytes(8, "little"), owner)
        self.assertEqual(vm.get_account(key), expected)
        if second:
            self.assertEqual(vm.get_account(entry), before)


if __name__ == "__main__":
    unittest.main()
