"""Independent order, source composition and spill reuse regressions."""
import tempfile
import unittest
from pathlib import Path

from rb import ir, project
from rb.compiler import Compiler, compile_program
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


REGISTER = """program register
checked integers
input count:u64
account book mut owned total:u64
pda book = ["book"]
require count <= 10 else 20
validate_pda book
book.total = count
accept
"""


class Order(unittest.TestCase):
    def test_capabilities(self):
        blob = ir.encode(REGISTER)
        self.assertEqual(blob[:5], ir.EXTENDED + bytes([ir.CHECKED | ir.ORDERED_PDAS]))
        self.assertTrue(compile_program(blob)[0])
        with self.assertRaises(ValueError):
            ir.decode(blob[:4] + bytes([ir.CHECKED]) + blob[5:])
        plain = ir.encode(REGISTER.replace("validate_pda book", ""))
        self.assertEqual(plain[4], ir.CHECKED)
        with self.assertRaises(ValueError):
            ir.decode(plain[:4] + blob[4:5] + plain[5:])

    def test_reserved_flags_and_narrow_loads(self):
        for bits in (8, 16, 32):
            valid = REGISTER.replace("book.total = count", f"book.total = load{bits}(book, 0)")
            self.assertTrue(compile_program(ir.encode(valid))[0])
            with self.assertRaises(ValueError):
                analyze(valid.replace(f"load{bits}(book, 0)", f"load{bits}(count, 0)"))
        for field in ("is_signer", "is_writable"):
            with self.assertRaises(ValueError):
                analyze(REGISTER.replace("book.total = count", f"book.{field} = 1"))
            with self.assertRaises(ValueError):
                analyze(REGISTER.replace("total:u64", f"total:u64 {field}:u8"))

    def test_invalid_order(self):
        for action in (
            "validate_pda missing",
            "if count > 1\nvalidate_pda book\nend",
            "validate_pda book\nvalidate_pda book",
            "book.total = 1\nvalidate_pda book",
            "for i in 0..2\nvalidate_pda book\ndone",
        ):
            with self.subTest(action=action), self.assertRaises(ValueError):
                analyze(REGISTER.replace("validate_pda book", action))

    def test_fragments_are_local(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            main = folder / "registry.root"
            fragment = folder / "guard.inc"
            fragment.write_text("validate_pda book")
            main.write_text(REGISTER.replace("validate_pda book", 'include "guard.inc"'))
            self.assertEqual(ir.encode(project.source(main)), ir.encode(REGISTER))
            for body in ('include "../guard.inc"', 'include "guard.inc"', 'use pkg', 'program other'):
                fragment.write_text(body)
                with self.assertRaises(ValueError):
                    project.source(main)
            with self.assertRaises(ValueError):
                project.source(main, text='include "../guard.inc"')

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_registry_in_vm(self):
        ordered = ir.encode(REGISTER)
        eager = ir.encode(REGISTER.replace("validate_pda book", ""))
        for blob, count, correct, code in (
            (ordered, 12, False, 20), (eager, 12, False, 10),
            (ordered, 9, False, 10), (ordered, 9, True, None),
        ):
            with self.subTest(count=count, correct=correct, code=code):
                self.execute(blob, count, correct, code, count)

    def execute(self, blob, count, correct, code, result):
        program = Pubkey.new_unique()
        vm = LiteSVM()
        vm.add_program(program, compile_program(blob)[0])
        payer = Keypair()
        vm.airdrop(payer.pubkey(), 10**9)
        key = Pubkey.find_program_address([b"book"], program)[0] if correct else Pubkey.new_unique()
        vm.set_account(key, Account(10**9, bytes(8), program))
        ix = Instruction(program, count.to_bytes(8, "little"), [AccountMeta(key, False, True)])
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        response = vm.send_transaction(tx)
        self.assertEqual(isinstance(response, FailedTransactionMetadata), code is not None)
        if code is not None:
            self.assertIn(f"Custom({code})", str(response.err()))
        self.assertEqual(vm.get_account(key).data, (0 if code else result).to_bytes(8, "little"))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_stack_reuse_and_joins(self):
        src = REGISTER.replace("book.total = count", """var total:u64 = 0
let safe:u64 = count
for i in 0..safe limit 10
    var inner:u64 = 2
    for j in 0..3
        if i == j
            inner = inner + 10
        else
            inner = inner + j
        end
    done
    total = total + inner
done
""" + "total = total + 1\n" * 270 + "book.total = total + safe")
        blob = ir.encode(src)
        compiler = Compiler(Program(blob))
        compiler.build()
        self.assertTrue(compiler.slot_reuse)
        self.assertLess(compiler.peak, 4096)
        for count in (0, 1, 3, 10):
            expected = count + 270 + sum(
                2 + sum(10 if i == j else j for j in range(3)) for i in range(count)
            )
            self.execute(blob, count, True, None, expected)


if __name__ == "__main__":
    unittest.main()
