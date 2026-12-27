"""Checked retirement of a page and of a redeemed admission ticket."""

import unittest
from importlib.util import find_spec
from struct import pack, pack_into
from unittest.mock import patch

from rb import ir, numeric, verify
from rb.compiler import Compiler, compile_program
from rb.dispatch import bundle
from rb.language import Program
from tools.check_bundle import check_bundle
from tools.check_records import check_records
from tools.check_writes import check_writes

try:
    from solders.account import Account
    from solders.compute_budget import set_compute_unit_limit
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.system_program import transfer, TransferParams
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


CLOSE = "close_owned(page, archive, librarian, page.authority)"
PAGE = """program retire
checked integers
input tag:u8
account librarian signer
account archive mut owned kind:u8
account page mut owned prefix kind:u8 authority:pubkey home:pubkey
require page.kind == 1
require archive.kind == 2
require page.home == archive.key
close_owned(page, archive, librarian, page.authority)
accept
"""

# All effect operands beyond the register window. The terminal statement
# follows a write to the recipient and may have to roll that write back.
TICKET = """program redeem
checked integers
input tag:u8
account a
account b
account c
account d
account usher signer
account boxoffice mut owned prefix outstanding:u64
account ticket mut owned prefix paid:u64 desk:pubkey stub:opaque4097 agent:pubkey
require ticket.paid != 0
require ticket.desk == boxoffice.key
boxoffice.outstanding = boxoffice.outstanding - 1
close_owned(ticket, boxoffice, usher, ticket.agent)
accept
"""


class Close(unittest.TestCase):
    def test_ir_policy(self):
        blob, typed = ir.encode_typed(PAGE)
        self.assertEqual(blob[:6], b"RB\x07\x01\x01\x01")
        self.assertEqual(typed.analysis.entry.writes, ("page", "archive"))
        self.assertEqual(ir.decode(blob)[-2], ["__rbi_close_owned", "page", "archive", "librarian", "authority"])
        old = ir.encode(PAGE.replace(CLOSE, "zero_tail(page)"))
        self.assertEqual(old[:5], ir.EXTENDED + bytes([ir.CHECKED | ir.ZERO_TAIL]))
        for invalid in (ir.EXTENDED + b"\1" + blob[6:], blob[:4] + b"\0" + blob[5:],
                        blob[:5] + b"\0" + blob[6:], blob[:5] + b"\3" + blob[6:],
                        blob[:5], blob[:6] + old[5:]):
            with self.assertRaises(ValueError):
                ir.decode(invalid)
        with self.assertRaisesRegex(ValueError, "close_owned verification"):
            verify.paths(Program(blob))
        with self.assertRaisesRegex(ValueError, "verification"):
            Compiler(Program(blob)).build(verify_all=True)

    def test_invalid_source(self):
        for old, new in [
            ("checked integers", ""), ("librarian signer", "librarian"),
            ("page mut owned prefix", "page owned prefix"),
            ("page mut owned prefix", "page mut prefix"),
            ("page mut owned prefix", "page mut owned grow"),
            ("page mut owned prefix", "page mut owned"),
            ("archive mut owned", "archive mut"),
            ("archive mut owned", "archive owned"),
            ("archive mut owned", "archive mut owned runtime_data"),
            ("page.authority)", "librarian.key)"), ("page.authority)", "page.owner)"),
            ("page.authority)", "page.key)"), ("page.authority)", "page.kind)"),
            ("page.authority)", "1)"), ("page.authority)", "page.authority, tag)"),
            ("page, archive,", "page, page,"), ("page, archive,", "page, missing,"),
            (CLOSE, "close(page, archive)"), (CLOSE, "close_pda(page, archive)"),
            (CLOSE, "page.authority = librarian.key\n" + CLOSE),
            (CLOSE, "zero_tail(page)\n" + CLOSE),
            (CLOSE, "store64(tail(page), 0, 1)\n" + CLOSE),
            (CLOSE, "move_lamports(page, archive, page.lamports)\n" + CLOSE),
            (CLOSE, "if tag == 0\n" + CLOSE + "\nend"),
            (CLOSE, "for i in 0..2\n" + CLOSE + "\ndone"),
            (CLOSE, CLOSE + "\narchive.kind = 0"),
        ]:
            with self.subTest(change=new), self.assertRaises(ValueError):
                compile_program(ir.encode(PAGE.replace(old, new)))

    def test_physical_ir_revalidation(self):
        physical = """program retire
account librarian signer
account archive mut owned kind:u8
account page mut owned prefix kind:u8 authority:pubkey home:pubkey
let __rbi_marker = 0
__rbi_close_owned page archive librarian authority
accept"""
        for old, new in (
            ("signer", ""), ("owned prefix", "owned grow"), ("owned prefix", "owned"),
            ("archive mut owned", "archive mut"), ("librarian authority", "librarian key"),
            ("librarian authority", "librarian kind"), ("librarian authority", "page authority"),
            ("__rbi_close_owned", "page.authority = librarian.key\n__rbi_close_owned"),
            ("__rbi_close_owned", "__rbi_zero_tail page\n__rbi_close_owned"),
            ("__rbi_close_owned", "__rbi_store64(tail(page), 0) = 1\n__rbi_close_owned"),
            ("accept", "archive.kind = 0\naccept"),
        ):
            with self.subTest(change=new), patch("rb.numeric.lower", return_value=(physical.replace(old, new), {})):
                blob = ir.encode("unused")
                with self.assertRaises(ValueError):
                    compile_program(blob)

    @unittest.skipUnless(find_spec("z3"), "install z3-solver for frame checks")
    def test_source_binding_and_independent_record_effect(self):
        physical, layout = numeric.lower(PAGE)
        for original, changed, reason in (
            ("archive librarian authority", "archive librarian home", "incorrect source close binding"),
            ("authority:pubkey home:pubkey", "home:pubkey authority:pubkey", "authority layout"),
        ):
            self.assertIn(original, physical)
            with patch("rb.numeric.lower", return_value=(physical.replace(original, changed), layout)):
                with self.assertRaisesRegex(ValueError, reason):
                    check_writes(PAGE)
        text = PAGE.replace("input tag", "record Log revision:u64\ninput tag")
        text = text.replace("archive mut owned", "archive mut owned prefix")
        text = text.replace(CLOSE, "zero_tail(archive)\nview mut log = tail(archive)[0] as Log\n"
                                  "    log.revision = 9\nendview\n" + CLOSE)
        self.assertEqual(ir.header(ir.encode(text)), (6, ir.CHECKED | ir.CLOSE_OWNED | ir.ZERO_TAIL | ir.TAIL_STORE))
        result = check_records(text)
        self.assertEqual([s["kind"] for s in result["word_only"]], ["clear", "close"])
        self.assertEqual([a["field"] for a in result["assignments"]], ["revision"])

    @unittest.skipUnless(find_spec("z3"), "install z3-solver for frame checks")
    def test_linked_words_and_mutations(self):
        routes = [(1, PAGE), (2, TICKET)]
        options = dict(outline=True, long_dispatch=True, decode_first=True)
        image = bundle(routes, **options)
        report = check_bundle(routes, image, records=True, **options)
        for handler, (_, text) in zip(report["handlers"], routes):
            site, = handler["sites"]
            self.assertEqual(site["kind"], "close")
            for optimize in (True, False):
                local, = check_writes(text, optimize)["sites"]
                for key in ("account", "authority", "signer", "header", "recipient"):
                    self.assertEqual(local[key], site[key])
            credit, debit, length = site["stores"]
            clear = site["pc"]
            # Account boundaries and lamport fields come from decoded operands.
            for pc in (credit, debit, length, clear-2):
                bad = bytearray(image)
                bad[120+8*pc+(4 if pc == clear-2 else 2)] ^= 1
                with self.assertRaisesRegex(ValueError, "unproved account close frame"):
                    check_bundle(routes, bytes(bad), **options)
            for pc in (clear, clear-1, credit-1, credit-2, credit-5, credit-9):
                bad = bytearray(image)
                bad[120+8*pc+1] ^= 1
                with self.assertRaisesRegex(ValueError, "unexpected instruction"):
                    check_bundle(routes, bytes(bad), **options)
            bad = bytearray(image)
            stub = report["handlers"][0]["start"] - 4
            pack_into("<i", bad, 124+8*stub, credit - stub - 1)
            with self.assertRaisesRegex(ValueError, "external jump"):
                check_bundle(routes, bytes(bad), **options)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_vm(self):
        for text in (PAGE, TICKET):
            for optimize in (True, False):
                image = compile_program(ir.encode(text), optimize=optimize)[0]
                for tail in (0, 1, 8, 4096, 65537):
                    with self.subTest(ticket=text == TICKET, optimize=optimize, tail=tail):
                        used = self.execute(image, text == TICKET, tail)
                for case in ("refund", "exact", "overflow", "wrong-recipient", "missing-signature",
                             "source-owner", "recipient-owner", "source-readonly", "recipient-readonly",
                             "short", "duplicate", "wrong-0", "wrong-8", "wrong-16", "wrong-31", "cu"):
                    with self.subTest(ticket=text == TICKET, optimize=optimize, case=case):
                        self.execute(image, text == TICKET, 65537, case, used)

    def execute(self, image, ticket, tail, case="", used=None):
        program, src, dst = [Pubkey.new_unique() for _ in range(3)]
        payer, signer = Keypair(), Keypair()
        vm = LiteSVM()
        vm.add_program(program, image)
        vm.airdrop(payer.pubkey(), 10**9)
        vm.airdrop(signer.pubkey(), 10**7)
        authority = bytearray(bytes(signer.pubkey()))
        if case.startswith("wrong-") and case != "wrong-recipient":
            authority[int(case.split("-")[1])] ^= 1
        home = bytes(src if case == "wrong-recipient" else dst)
        if ticket:
            header = pack("<Q", 17) + home + b"!"*4097 + bytes(authority)
            before, after = (pack("<Q", n) + b"untouched" for n in (3, 2))
        else:
            header = b"\1" + bytes(authority) + home
            before = after = b"\2"
        data = header[:-1] if case == "short" else header + b"\xa5"*tail
        amount = vm.minimum_balance_for_rent_exemption(len(data)) + 17
        balance = (1 << 64) - amount if case in ("exact", "overflow") else 10**9
        if case == "exact":
            balance -= 1
        page = Account(amount, data, Pubkey.new_unique() if case == "source-owner" else program)
        archive = Account(balance, before, Pubkey.new_unique() if case == "recipient-owner" else program)
        vm.set_account(src, page)
        vm.set_account(dst, archive)
        neighbors = [Pubkey.new_unique() for _ in range(4 if ticket else 0)]
        neighbor = Account(10**7, b"guard", program)
        for key in neighbors:
            vm.set_account(key, neighbor)
        signed = case != "missing-signature"
        accounts = [AccountMeta(k, False, False) for k in neighbors] + [
            AccountMeta(signer.pubkey(), signed, False),
            AccountMeta(dst, False, case != "recipient-readonly"),
            AccountMeta(dst if case == "duplicate" else src, False, case != "source-readonly")]
        instructions = [Instruction(program, b"\x01", accounts)]
        if case == "refund":
            instructions.append(transfer(TransferParams(from_pubkey=payer.pubkey(), to_pubkey=src, lamports=10**7)))
        if case == "cu":
            instructions.insert(0, set_compute_unit_limit(used - 1))
        tx = Transaction.new_signed_with_payer(instructions, payer.pubkey(),
                                              [payer, signer] if signed else [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        success = case in ("", "exact", "refund")
        self.assertEqual(isinstance(result, FailedTransactionMetadata), not success, str(result))
        if not success:
            reason = {"overflow": 11, "short": 6, "missing-signature": 3, "duplicate": 2,
                      "source-readonly": 4, "recipient-readonly": 4, "wrong-recipient": 13}.get(case, 9)
            self.assertIn("ComputationalBudgetExceeded" if case == "cu" else f"Custom({reason})", str(result.err()))
        self.assertEqual(vm.get_account(dst), Account(balance + amount, after, program) if success else archive)
        closed = Account(10**7, b"", program) if case == "refund" else None
        self.assertEqual(vm.get_account(src), closed if success else page)
        for key in neighbors:
            self.assertEqual(vm.get_account(key), neighbor)
        if success:
            return result.compute_units_consumed()
