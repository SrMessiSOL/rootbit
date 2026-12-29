"""Select the ABI status on a literal account owner guard without changing behavior."""
from struct import pack
import unittest
from rb.dispatch import bundle

try:
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ModuleNotFoundError as exc:
    if exc.name != "solders":
        raise
    LiteSVM = None


@unittest.skipIf(LiteSVM is None, "solders required")
class OwnerStatus(unittest.TestCase):
    def test_immediate_boundary_checks_each_owner_word_after_a_write(self):
        data = pack("<QQQQ", 0, 2**31-1, 2**31, 2**64-1)
        self.replay(Pubkey.from_bytes(data), tuple(
            Pubkey.from_bytes(data[:i] + bytes([data[i] ^ 1]) + data[i+1:]) for i in (0, 8, 16, 24)))

    def test_certificate(self):
        self.replay(Pubkey.from_bytes(bytes([33])*32), (Pubkey.from_bytes(bytes([30])*32),))

    def replay(self, issuer, others):
        pid, registry, cert = (Pubkey.from_bytes(bytes([i]) * 32) for i in range(30, 33))
        payer = Keypair.from_seed(bytes([34]) * 32)
        source = f"""program certificate
checked integers
input action:u8
account registry mut owned count:u64
account certificate
registry.count = registry.count + 1
require owned_by_key(certificate, "{issuer}") == 1 else 19
accept
"""
        for errors, status in (({}, "InvalidAccountData"),
                               ({"owner.other": 37}, "InvalidAccountData"),
                               ({"owner.certificate": 37}, "Custom(37)"),
                               ({"owner.certificate": "IncorrectProgramId"}, "IncorrectProgramId")):
            code = bundle([(24, source)], decode_first=True, errors=errors)
            for owner in (issuer, *others):
                correct = owner == issuer
                with self.subTest(errors=errors, owner=owner):
                    vm = LiteSVM()
                    vm.add_program(pid, code)
                    vm.set_account(payer.pubkey(), Account(10**9, b"", Pubkey.default()))
                    vm.set_account(registry, Account(10**8, pack("<Q", 5), pid))
                    evidence = Account(10**8, b"test", owner)
                    vm.set_account(cert, evidence)
                    ix = Instruction(pid, bytes([24]), [AccountMeta(registry, False, True),
                                                       AccountMeta(cert, False, False)])
                    tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
                    result = vm.send_transaction(tx)
                    self.assertEqual(isinstance(result, FailedTransactionMetadata), not correct)
                    if not correct:
                        self.assertIn(status, str(result.err()))
                    self.assertEqual(vm.get_account(cert), evidence)
                    self.assertEqual(vm.get_account(registry), Account(10**8, pack("<Q", 5 + correct), pid))
