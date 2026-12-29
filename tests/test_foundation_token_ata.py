"""Admission and execution of the bounded ATA → SPL sequence."""
from importlib.util import find_spec
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest

from rb.dispatch import bundle
from rb.language import SPL, SPL22


FIXTURE = Path(__file__).resolve().parents[1] / "scale/foundation/token_pinocchio.root"
ATA = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"


def fixed_source():
    return FIXTURE.read_text(encoding="utf8").replace("destination mut\n", "destination mut token\n")


class DestinationAdmission(unittest.TestCase):
    def test_reject_unknown_targets_permissions_and_layout_changes(self):
        source = fixed_source()
        payment = next(line for line in source.splitlines() if line.startswith("invoke(spl"))
        other = "5w5aSyzkAmgYBcG3qop5EuLgpbMhAe7rnneuFkGjYKYc"
        for old, new in (
            ("destination mut token", "destination mut owned"),
            ("destination mut token", "destination mut token2022"),
            ("destination mut token", "destination mut token allow_frozen"),
            ("source mut token", "source mut"),
            ("write_sign(funding)", "write(funding)"),
            ("read(system),read(spl)", "read(spl),read(system)"),
            ("read(mintkey),", ""),
            ("u8(1)", "u8(0)"),
            ("u8(1)", "u8(1),u8(1)"),
            ("u8(1)", "u8(tag)"),
            ("u8(3)", "u8(7)"),
            ("u64(amount)", "u64(1)"),
            ("write(source),write(destination)", "write(destination),write(source)"),
            ("read(recipient)", "read(owner)"),
            ("11111111111111111111111111111111", other),
            (ATA, other),
            (SPL, SPL22),
            ("account recipient", "account recipient\naccount extra alias recipient"),
            ("accept", payment + "\naccept"),
            ("invoke(associated", payment + "\ninvoke(associated"),
        ):
            with self.subTest(old=old, new=new):
                self.assertIn(old, source)
                with self.assertRaisesRegex(ValueError, "unsupported CPI sequence"):
                    bundle([(2, source.replace(old, new))])

    def test_opaque_destination_allows_only_the_terminal_pinned_pair(self):
        source = FIXTURE.read_text(encoding="utf8")
        for old, new in (
            ("destination mut", "destination mut prefix prior:u64"),
            ("destination mut", "destination mut prior:u64"),
            ("read(mintkey)", "read(source)"),
            ("write(destination),sign(owner)", "write(funding),sign(owner)"),
            ("write(source),write(destination)", "write(destination),write(source)"),
            ("u64(amount)", "u64(destination.lamports)"),
            ("u8(3)", "u8(12)"),
            ("read(recipient)", "read(owner)"),
            ("source mut token", "source mut token2022"),
            ("invoke(associated", "account spare alias recipient\ninvoke(associated"),
            ("accept", "require amount > 0 else 20\naccept"),
            (SPL, SPL22),
            (ATA, "5w5aSyzkAmgYBcG3qop5EuLgpbMhAe7rnneuFkGjYKYc"),
        ):
            with self.subTest(old=old, new=new):
                self.assertIn(old, source)
                with self.assertRaisesRegex(ValueError, "unsupported CPI sequence"):
                    bundle([(2, source.replace(old, new))])

    def test_account_names_and_selector_are_independent(self):
        renamed = FIXTURE.read_text(encoding="utf8")
        for old, new in (("send", "disbursement"), ("funding", "sponsor"), ("destination", "credit"),
                         ("source", "debit"), ("associated", "registry"), ("amount", "units")):
            renamed = renamed.replace(old, new)
        self.assertTrue(bundle([(19, renamed)]).startswith(b"\x7fELF"))


@unittest.skipUnless(find_spec("solders"), "solders required")
class TokenReplay(unittest.TestCase):
    def test_alias_policy_requires_real_peer_and_expected_difference(self):
        from scale.foundation import token
        with self.assertRaisesRegex(ValueError, "require original ELFs"):
            token.policy_cases(None)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                token.policy_cases(root)
            # Substitution would incorrectly hide the known difference.
            path = root / (token.PATHS["pinocchio"] + ".so")
            path.parent.mkdir(parents=True)
            path.write_bytes(token.compile_token("pinocchio"))
            with self.assertRaisesRegex(ValueError, "destination aliases source"):
                token.policy_cases(root)

    def test_record_cpis_rejections_and_late_rollback_in_model_mode(self):
        from scale.foundation.token import run
        rows = run()
        self.assertEqual([row["status"] for row in rows], ["model-only"] * 3)
        self.assertEqual([sum(c["cpis"] for c in row["cases"]) for row in rows], [9, 52, 9])
        self.assertEqual([len(row["cases"]) for row in rows], [7, 15, 7])
        for row in rows:
            self.assertEqual(row["cases"][6]["instructions"], 2)
            self.assertEqual(row["cases"][6]["error"], 1)
        self.assertEqual(rows[2]["cases"][3]["error"], 42)
        create, reuse, early, late = rows[1]["cases"][7:11]
        self.assertEqual([c["cpis"] for c in (create, reuse, early, late)], [6, 8, 6, 8])
        self.assertEqual([c["source_amount"] for c in (create, reuse, early, late)], [9, 7, 10, 10])
        self.assertEqual([c["destination_amount"] for c in (create, reuse, early, late)], [1, 3, None, None])
        self.assertGreater(create["destination_rent"], 0)
        self.assertGreater(reuse["destination_rent"], 0)
        self.assertNotEqual(create["destination_rent"], reuse["destination_rent"])
        for case in (early, late):
            self.assertEqual(case["error"], 1)
            self.assertEqual(case["destination_rent"], 0)
            self.assertEqual(case["fee"], 10_000)
        self.assertEqual([c["error"] for c in rows[1]["cases"][11:]],
                         [0, "IllegalOwner", "IllegalOwner", "InvalidSeeds"])

    def test_unlinked_profiles_rebuild_transfer_after_creation(self):
        from rb import ir
        from rb.compiler import compile_program
        from scale.foundation import token as t

        blob = ir.encode(FIXTURE.read_text(encoding="utf8"))
        for optimize in (False, True):
            image = compile_program(blob, optimize=optimize)[0]
            for name, amounts, balance, error, options in t.vectors("pinocchio"):
                if options.get("destination") != "missing":
                    continue
                with self.subTest(optimize=optimize, name=name):
                    case, _ = t.replay(image, "pinocchio", name, amounts, balance, error, **options)
                    self.assertEqual(case["cpis"], 4 + 2 * len(amounts))

    def test_capped_grant_reads_source_and_signer_after_resized_destination(self):
        """Independent ABI with every fixed role after the growing account."""
        from solders.token.state import Mint, TokenAccount, TokenAccountState
        from scale.foundation import token as t

        program = f"""program grant
checked integers
input tag:u8 units:u64
account credit mut
account treasury mut token
account manager signer
account beneficiary
account asset
account sponsor signer mut
callee registry "{ATA}"
callee ledger "{SPL}"
callee sys "11111111111111111111111111111111"
require units <= 4 else 27
invoke(registry,[write_sign(sponsor),write(credit),read(beneficiary),read(asset),read(sys),read(ledger)],[u8(1)])
invoke(ledger,[write(treasury),write(credit),sign(manager)],[u8(3),u64(units)])
accept
"""
        asset = t.Pubkey.from_string(SPL)
        credit = t.get_associated_token_address(t.RECIPIENT, t.MINT, asset)
        treasury = t.OTHER
        roles = [credit, treasury, t.OWNER, t.RECIPIENT, t.MINT, t.FUNDER, t.ATA, asset, t.SYSTEM]
        metas = [t.AccountMeta(k, k in (t.OWNER, t.FUNDER), k in (credit, treasury, t.FUNDER))
                 for k in roles]

        def wallet(owner, amount, lamports):
            data = bytes(TokenAccount(t.MINT, owner, amount, None, TokenAccountState.Initialized, None, 0))
            return t.Account(lamports, data, asset)

        for opts in ({}, t.OPTIONS):
            image = bundle([(19, program)], **opts)
            for quantity in (4, 5):
                with self.subTest(opts=opts, quantity=quantity):
                    vm = t.LiteSVM()
                    vm.add_program(t.PROGRAM, image)
                    for who in (t.FUNDER, t.OWNER, t.RECIPIENT):
                        vm.set_account(who, t.Account(10**9, b"", t.SYSTEM))
                    vm.set_account(t.MINT, t.Account(10**8, bytes(Mint(None, 20, 6, True)), asset))
                    vm.set_account(treasury, wallet(t.OWNER, 20, 10**8))
                    ix = t.Instruction(t.PROGRAM, pack("<BQ", 19, quantity), metas)
                    tx = t.Transaction.new_signed_with_payer([ix], t.FUNDER, [t.PAYER, t.ACTOR],
                                                             vm.latest_blockhash())
                    result = vm.send_transaction(tx)
                    if quantity == 4:
                        self.assertNotIsInstance(result, t.FailedTransactionMetadata)
                        rent = vm.minimum_balance_for_rent_exemption(165)
                        self.assertEqual(vm.get_account(credit), wallet(t.RECIPIENT, 4, rent))
                        self.assertEqual(vm.get_account(treasury), wallet(t.OWNER, 16, 10**8))
                        self.assertEqual(len(t.cpi_trace(result, tx)[0]), 6)
                    else:
                        self.assertEqual(result.err(), t.TransactionErrorInstructionError(0, t.InstructionErrorCustom(27)))
                        self.assertIsNone(vm.get_account(credit))
                        self.assertEqual(vm.get_account(treasury), wallet(t.OWNER, 20, 10**8))
                        self.assertFalse(any(result.meta().inner_instructions()))

    def test_fixed_destinations_still_reject_before_payment(self):
        from solders.token.state import Mint, TokenAccount, TokenAccountState
        from solders.transaction_status import InstructionErrorFieldless
        from scale.foundation import token as t

        asset = t.Pubkey.from_string(SPL)
        source = t.get_associated_token_address(t.OWNER, t.MINT, asset)
        dest = t.get_associated_token_address(t.RECIPIENT, t.MINT, asset)
        image = bundle([(2, fixed_source())], **t.OPTIONS)

        def wallet(owner, initialized=True):
            state = TokenAccountState.Initialized if initialized else TokenAccountState.Uninitialized
            return bytes(TokenAccount(t.MINT, owner, 10, None, state, None, 0))

        data = wallet(t.RECIPIENT)
        for label, key, account, error in (
            ("absent", dest, None, 6),
            ("wrong owner", dest, t.Account(10**8, data, t.SYSTEM), 7),
            ("truncated", dest, t.Account(10**8, data[:100], asset), 6),
            ("uninitialized", dest, t.Account(10**8, wallet(t.RECIPIENT, False), asset), 7),
            ("wrong PDA", t.OTHER, t.Account(10**8, data, asset), None),
        ):
            with self.subTest(label=label):
                vm = t.LiteSVM()
                vm.add_program(t.PROGRAM, image)
                for who in (t.FUNDER, t.OWNER, t.RECIPIENT):
                    vm.set_account(who, t.Account(10**9, b"", t.SYSTEM))
                vm.set_account(t.MINT, t.Account(10**8, bytes(Mint(None, 20, 6, True)), asset))
                original = t.Account(10**8, wallet(t.OWNER), asset)
                vm.set_account(source, original)
                if account:
                    vm.set_account(key, account)
                roles = [t.MINT, source, key, t.OWNER, t.RECIPIENT, t.FUNDER, t.SYSTEM, asset, t.ATA]
                metas = [t.AccountMeta(k, k in (t.OWNER, t.FUNDER), k in (source, key, t.FUNDER))
                         for k in roles]
                ix = t.Instruction(t.PROGRAM, pack("<BQ", 2, 1), metas)
                tx = t.Transaction.new_signed_with_payer([ix], t.FUNDER, [t.PAYER, t.ACTOR],
                                                         vm.latest_blockhash())
                result = vm.send_transaction(tx)
                cause = t.InstructionErrorCustom(error) if error else InstructionErrorFieldless.InvalidSeeds
                self.assertEqual(result.err(), t.TransactionErrorInstructionError(0, cause))
                self.assertEqual(vm.get_account(key), account)
                self.assertEqual(vm.get_account(source), original)
                inner, = result.meta().inner_instructions()
                self.assertEqual(len(inner), 0 if error else 1)
                if inner:
                    self.assertEqual(tx.message.account_keys[inner[0].instruction().program_id_index], t.ATA)
