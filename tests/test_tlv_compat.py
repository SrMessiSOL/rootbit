"""Keep the published TLV tail rule while testing the new opt-in reader."""
import unittest

from rb.compiler import compile_program
from rb.ir import encode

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


@unittest.skipIf(LiteSVM is None, "requires solders")
class ExtensionTail(unittest.TestCase):
    def run_query(self, suffix, tail):
        source = f"""program extensions
account s token2022
require has_extension{suffix}(s, TransferFeeAmount) == 0
accept
"""
        vm = LiteSVM()
        pid, key = Pubkey.new_unique(), Pubkey.new_unique()
        wallet = Keypair.from_seed(bytes([12])*32)
        owner = Pubkey.from_string("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")
        vm.add_program(pid, compile_program(encode(source))[0])
        vm.airdrop(wallet.pubkey(), 10**9)
        data = bytearray(166)
        data[108], data[165] = 1, 2
        vm.set_account(key, Account(10**8, bytes(data) + tail, owner))
        ix = Instruction(pid, b"", [AccountMeta(key, False, False)])
        tx = Transaction.new_signed_with_payer([ix], wallet.pubkey(), [wallet], vm.latest_blockhash())
        res = vm.send_transaction(tx)
        return str(res.err()) if isinstance(res, FailedTransactionMetadata) else None

    def test_truncated_type(self):
        for suffix in ("", "_compat"):
            self.assertIsNone(self.run_query(suffix, b""))
            self.assertIsNone(self.run_query(suffix, bytes(2)))
        self.assertIsNone(self.run_query("", b"\x02"))
        self.assertIn("7", self.run_query("_compat", b"\x02"))
