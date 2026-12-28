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


class ExistingDestination(unittest.TestCase):
    def test_reject_unknown_targets_permissions_and_layout_changes(self):
        source = FIXTURE.read_text(encoding="utf8")
        payment = next(line for line in source.splitlines() if line.startswith("invoke(spl"))
        other = "5w5aSyzkAmgYBcG3qop5EuLgpbMhAe7rnneuFkGjYKYc"
        for old, new in (
            ("destination mut token", "destination mut"),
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

    def test_account_names_and_selector_are_independent(self):
        renamed = FIXTURE.read_text(encoding="utf8")
        for old, new in (("send", "disbursement"), ("funding", "sponsor"), ("destination", "credit"),
                         ("source", "debit"), ("associated", "registry"), ("amount", "units")):
            renamed = renamed.replace(old, new)
        self.assertTrue(bundle([(19, renamed)]).startswith(b"\x7fELF"))


@unittest.skipUnless(find_spec("solders"), "solders required")
class TokenReplay(unittest.TestCase):
    def test_creation_gap_requires_real_peer_and_expected_difference(self):
        from scale.foundation import token
        with self.assertRaisesRegex(ValueError, "requires the original ELF"):
            token.differences(None)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                token.differences(root)
            # Substitution would incorrectly hide the known difference.
            path = root / (token.PATHS["pinocchio"] + ".so")
            path.parent.mkdir(parents=True)
            path.write_bytes(token.compile_token("pinocchio"))
            with self.assertRaisesRegex(ValueError, "missing ATA outcome changed"):
                token.differences(root)

    def test_record_cpis_rejections_and_late_rollback_in_model_mode(self):
        from scale.foundation.token import run
        rows = run()
        self.assertEqual([row["status"] for row in rows], ["model-only"] * 3)
        self.assertEqual([sum(c["cpis"] for c in row["cases"]) for row in rows], [9, 18, 9])
        for row in rows:
            self.assertEqual(len(row["cases"]), 7)
            self.assertEqual(row["cases"][-1]["instructions"], 2)
            self.assertEqual(row["cases"][-1]["error"], 1)
        self.assertEqual(rows[2]["cases"][3]["error"], 42)

    def test_bad_destinations_do_not_reach_payment(self):
        from solders.token.state import Mint, TokenAccount, TokenAccountState
        from solders.transaction_status import InstructionErrorFieldless
        from scale.foundation import token as t

        asset = t.Pubkey.from_string(SPL)
        source = t.get_associated_token_address(t.OWNER, t.MINT, asset)
        dest = t.get_associated_token_address(t.RECIPIENT, t.MINT, asset)
        image = t.compile_token("pinocchio")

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
