"""A sponsor buys a classic token account controlled by another wallet."""
from struct import pack
import unittest

from rb import ir
from rb.compiler import Compiler, compile_program
from rb.language import Program
from rb.profile import analyze

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.token import ID as TOKEN
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None


SOURCE = """program sponsored_wallet
checked integers
input tag:u8
account sponsor mut signer
callee sys "11111111111111111111111111111111"
account beneficiary
account asset metadata:opaque82
account wallet mut
callee classic "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
pda wallet = ["gift", beneficiary.key, asset.key]
require tag == 71 else 101
let when:u64 = clock_slot()
create_pda(sponsor, wallet, sys, classic, asset, beneficiary)
log64(71, when, 0, 0, 0)
accept
"""


class TokenPda(unittest.TestCase):
    def test_profile(self):
        blob, typed = ir.encode_typed(SOURCE)
        self.assertFalse(typed.analysis.fallback)
        compiler = Compiler(Program(blob))
        compiler.build()
        calls = [name for s in analyze(compiler)["sections"] for name in s["syscalls"]]
        self.assertEqual(calls, ["find_pda", "get_clock_sysvar", "get_rent_sysvar",
                                 *["invoke_signed"] * 4, "log_64"])

    def test_reject_unsupported_creations(self):
        for before, after in (
            ("sponsor mut signer", "sponsor mut"),
            ("wallet mut", "wallet mut owned"),
            ("wallet mut", "wallet mut junk:u8"),
            ("wallet mut", "wallet mut signer"),
            ("asset metadata:opaque82", "asset metadata:opaque81"),
            ("asset.key]", "asset.key, explicit_bump(tag)]"),
            ("beneficiary.key", "beneficiary.owner"),
            ("11111111111111111111111111111111", "SysvarRent111111111111111111111111111111111"),
            ("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"),
            ("log64(71", "require tag == 71 else 102\nlog64(71"),
            ("log64(71, when", "log64(71, wallet.lamports"),
            ("asset, beneficiary)", "wallet, beneficiary)"),
            ("asset, beneficiary)", "asset, sys)"),
            ("create_pda(", "validate_pda wallet\ncreate_pda("),
        ):
            with self.subTest(after=after), self.assertRaises(ValueError):
                compile_program(ir.encode_typed(SOURCE.replace(before, after))[0])

    @unittest.skipUnless(LiteSVM, "requires solders")
    def test_sponsored_wallet(self):
        blob = ir.encode_typed(SOURCE)[0]
        for optimize in (False, True):
            image, _ = compile_program(blob, optimize, register_alloc=optimize, typed_ranges=optimize)
            for mode in ("new", "partial", "surplus", "bad mint", "foreign", "nonempty", "zero rate"):
                with self.subTest(optimize=optimize, mode=mode):
                    self.exercise(image, mode)

    def exercise(self, image, mode):
        vm = LiteSVM()
        program, asset, beneficiary = [Pubkey.from_bytes(bytes([i])*32) for i in (90, 91, 92)]
        sponsor = Keypair.from_seed(bytes([93])*32)
        payer, system = sponsor.pubkey(), Pubkey.default()
        wallet, _ = Pubkey.find_program_address([b"gift", bytes(beneficiary), bytes(asset)], program)
        vm.add_program(program, image)
        vm.airdrop(payer, 10**9)
        rate = 0 if mode == "zero rate" else 7000
        vm.set_rent(vm.get_rent().with_lamports_per_byte(rate))
        rent = vm.minimum_balance_for_rent_exemption(165)
        self.assertEqual(rent, max(1, rate * 293))
        mint = bytes(44) + bytes([9, int(mode != "bad mint")]) + bytes(36)
        vm.set_account(asset, Account(10**8, mint, TOKEN))
        vm.set_account(beneficiary, Account(10**8, b"", system))
        start = {"partial": rent-3, "surplus": rent+9, "foreign": rent, "nonempty": rent}.get(mode, 0)
        if start:
            vm.set_account(wallet, Account(start, b"x" if mode == "nonempty" else b"",
                                           program if mode == "foreign" else system))
        roles = [AccountMeta(key, key == payer, key in (payer, wallet))
                 for key in (payer, system, beneficiary, asset, wallet, TOKEN)]
        ix = Instruction(program, bytes([71]), roles)
        tx = Transaction.new_signed_with_payer([ix], payer, [sponsor], vm.latest_blockhash())
        before = {key: vm.get_account(key) for key in tx.message.account_keys}
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        self.assertEqual(failed, mode in ("bad mint", "foreign", "nonempty", "zero rate"), str(result))
        if mode == "zero rate":
            self.assertIn("InvalidAccountData", str(result.err()))
        meta = result.meta() if failed else result
        self.assertEqual(meta.fee(), 5000)
        topup = max(0, rent - start)
        expected = dict(before)
        expected[payer] = Account(10**9 - meta.fee() - (0 if failed else topup), b"", system)
        if not failed:
            token = bytes(asset) + bytes(beneficiary) + bytes(44) + b"\x01" + bytes(56)
            expected[wallet] = Account(start + topup, token, TOKEN)
        self.assertEqual({key: vm.get_account(key) for key in before}, expected)
        payloads = [bytes(entry.instruction().data) for entries in meta.inner_instructions() for entry in entries]
        expected_calls = ([pack("<IQ", 2, topup)] if topup else []) + [
            pack("<IQ", 8, 165), pack("<I", 1) + bytes(TOKEN), b"\x12" + bytes(beneficiary)]
        self.assertEqual(payloads, [] if mode in ("foreign", "nonempty", "zero rate") else expected_calls)
        events = [s for s in meta.logs() if s.startswith("Program log: 0x47,")]
        self.assertEqual(len(events), int(not failed))
