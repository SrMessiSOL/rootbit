"""Boundary and failure cases for page-visits account creation."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders"), "solders required")
class FoundationPDA(unittest.TestCase):
    def test_zero_rate_never_reports_success_for_a_disappearing_account(self):
        from scale.foundation import pda as p
        from solders.sysvar import RENT
        user = p.Pubkey.from_bytes(bytes([86]) * 32)
        page, bump = p.Pubkey.find_program_address([p.PREFIX, bytes(user)], p.PROGRAM)
        payer = p.PAYER.pubkey()
        for explicit in (False, True):
            src = (p.HERE / "pda_create_native.root").read_text(encoding="utf8")
            metas = [p.AccountMeta(key, key == payer, key in (payer, page))
                     for key in (page, user, payer, p.SYSTEM)]
            if explicit:
                src = src.replace("pda page =", "account rent rentvar\npda page =")
                src = src.replace("page, system)", "page, system, rent)")
                metas.append(p.AccountMeta(RENT, False, False))
            image = p.bundle([(0, src)], **p.OPTIONS)
            for rate in (0, 1000):
                vm = p.LiteSVM()
                vm.set_rent(p.Rent(rate))
                vm.add_program(p.PROGRAM, image)
                for key in (payer, user):
                    vm.set_account(key, p.Account(p.CASH, b"", p.SYSTEM))
                ix = p.Instruction(p.PROGRAM, bytes(4) + bytes([bump]), metas)
                tx = p.Transaction.new_signed_with_payer([ix], payer, [p.PAYER], vm.latest_blockhash())
                result = vm.send_transaction(tx)
                if rate:
                    self.assertNotIsInstance(result, p.FailedTransactionMetadata)
                    self.assertEqual(vm.get_account(page), p.Account(133000, bytes(5), p.PROGRAM))
                else:
                    self.assertEqual(result.err(), p.TransactionErrorInstructionError(
                        0, p.InstructionErrorFieldless.InvalidAccountData))
                    self.assertFalse(any(result.meta().inner_instructions()))
                    self.assertIsNone(vm.get_account(page))
                    self.assertEqual(vm.get_balance(payer), p.CASH - result.meta().fee())

    def test_zero_initialized_creation_dynamic_rent_and_late_failure(self):
        from scale.foundation import pda
        native, pin = pda.run()
        self.assertEqual([len(row["cases"]) for row in (native, pin)], [7, 11])
        for row in (native, pin):
            self.assertEqual(row["status"], "model-only")
            self.assertIsNone(row["upstream_sha256"])
            cases = {case["name"]: case for case in row["cases"]}
            zero = cases["create 0"]
            self.assertEqual(zero["page_sha256"], cases["create 256"]["page_sha256"])
            self.assertNotEqual(zero["bump"], cases["create alternate valid address"]["bump"])
            self.assertNotEqual(zero["rent"], cases["create with changed rent"]["rent"])
            self.assertEqual(cases["create with changed rent"]["rent"], 1330000)
            self.assertEqual(cases["missing system"]["cpis"], 0)
            rollback = cases["rollback creation"]
            self.assertEqual((rollback["error_index"], rollback["cpis"]), (1, 1))
            self.assertIsNone(rollback["page_sha256"])
        undo = cases["rollback creation and increment"]
        self.assertEqual((undo["error_index"], undo["cpis"]), (2, 1))
        self.assertIsNone(undo["page_sha256"])

    def test_rootbit_refuses_invalid_pda_or_payer_before_cpi(self):
        from scale.foundation import pda
        for variant in ("native", "pinocchio"):
            image = pda.compile_visits(variant)
            for fault in ("address", "bump", "unsigned"):
                with self.subTest(variant=variant, fault=fault):
                    result, _ = pda.execute(image, variant, fault, fault=fault)
                    self.assertEqual(result["error"], "MissingRequiredSignature" if fault == "unsigned"
                                     else "InvalidSeeds")
                    self.assertEqual(result["cpis"], 0)
                    self.assertIsNone(result["page_sha256"])

    def test_missing_reference_fails(self):
        from scale.foundation import pda
        with TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                pda.run(Path(tmp))
            with self.assertRaises(FileNotFoundError):
                pda.differences(Path(tmp))
        with self.assertRaisesRegex(ValueError, "require original ELFs"):
            pda.differences(None)

    def test_unexpected_error_agreement_requires_review(self):
        from scale.foundation import pda
        with TemporaryDirectory() as tmp:
            peer = Path(tmp, "basics/program-derived-addresses/native/program.so")
            peer.parent.mkdir(parents=True)
            peer.write_bytes(pda.compile_visits("native"))
            # Substituting Rootbit for the original would conceal the known
            # difference. Fail even though both programs still reject.
            with self.assertRaisesRegex(ValueError, "PrivilegeEscalation"):
                pda.differences(Path(tmp))
            # Missing-System combinations match. Wrong System instead needs
            # a runtime MissingAccount, even though Custom(5) rolls back too.
            with self.assertRaisesRegex(ValueError, "MissingAccount"):
                pda.policy_cases(Path(tmp))
        with self.assertRaisesRegex(ValueError, "require original ELFs"):
            pda.policy_cases(None)
