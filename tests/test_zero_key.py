"""Typed, fixed key clearing must preserve the rest of each record."""
from importlib.util import find_spec
import unittest

from rb import ir
from rb.compiler import Compiler
from rb.language import Program


LEASE = """program registry
checked integers
input step:u8
account lease mut owned before:u8 delegate:pubkey issuer:pubkey after:u64
require step != 0 else 51
lease.delegate = zero_key()
require step != 2 else 52
accept
"""

DESK = """program dispatch_desk
checked integers
input close:u8
account parcel signer mut owned prefix keeper:pubkey courier:pubkey flag:u8
if close == 1
    parcel.courier = zero_key()
    parcel.flag = 0
else
    parcel.courier = parcel.keeper
    parcel.flag = 1
end
accept
"""


def build(source, optimize=True):
    return Compiler(Program(ir.encode(source)), optimize).build()[0]


class TypedZero(unittest.TestCase):
    def test_reject_bad_targets_and_shape(self):
        for old, new in (("mut owned", "owned"), ("mut owned", "mut"),
                         ("lease.delegate", "lease.key"), ("lease.delegate", "lease.owner"),
                         ("lease.delegate", "lease.before"), ("lease.delegate", "lease.after"),
                         ("zero_key()", "zero_key(1)"), ("zero_key()", "zero_key(x=1)"),
                         ("zero_key()", "lease.zero_key()"), ("zero_key()", "0"),
                         ("checked integers\n", ""),
                         ("require step != 0 else 51", "fn zero_key() -> u64 = 1")):
            with self.subTest(replacement=new), self.assertRaises(ValueError):
                build(LEASE.replace(old, new))
        with self.assertRaises(ValueError):
            build(LEASE.replace("delegate:pubkey", "delegate:pubkey[2]")
                  .replace("lease.delegate", "lease.delegate[step]"))

    def test_numeric_function_still_has_its_declared_type(self):
        build(LEASE.replace("require step != 0 else 51", "fn zero_key() -> u64 = 9")
              .replace("lease.delegate =", "lease.after ="))


@unittest.skipUnless(find_spec("solders"), "install solders")
class SignedZero(unittest.TestCase):
    def execute(self, source, optimize, step, before, expected, error=None, writable=True):
        from solders.account import Account
        from solders.instruction import AccountMeta, Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata

        program = Pubkey.from_bytes(bytes([80])*32)
        payer, state = (Keypair.from_seed(bytes([n])*32) for n in (81, 82))
        key = state.pubkey()
        vm = LiteSVM()
        image = build(source, optimize)
        vm.add_program(program, image)
        vm.airdrop(payer.pubkey(), 10**9)
        vm.set_account(key, Account(10**8, before, program))
        ix = Instruction(program, bytes([step]), [AccountMeta(key, True, writable)])
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer, state], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        self.assertEqual(failed, error is not None, str(result))
        if failed:
            self.assertIn(error, str(result.err()))
        self.assertEqual(vm.get_account(key), Account(10**8, expected, program))
        return len(image), (result.meta() if failed else result).compute_units_consumed()

    def test_unaligned_clear_and_rollback(self):
        data = bytes(range(1, 74))
        cleared = data[:1]+bytes(32)+data[33:]
        for opt in (False, True):
            self.execute(LEASE, opt, 1, data, cleared)
            self.execute(LEASE, opt, 1, cleared, cleared)
            self.execute(LEASE, opt, 0, data, data, "Custom(51)")
            self.execute(LEASE, opt, 2, data, data, "Custom(52)")
            self.execute(LEASE, opt, 2, data, data, "Custom(4)", writable=False)

    def test_adjacent_copy_and_prefix_tail(self):
        data = bytes(range(1, 98))
        closed = data[:32]+bytes(33)+data[65:]
        assigned = data[:32]*2+bytes([1])+data[65:]
        for opt in (False, True):
            self.execute(DESK, opt, 1, data, closed)
            self.execute(DESK, opt, 0, closed, assigned)
            self.execute(DESK, opt, 1, data[:64], data[:64], "Custom(6)")
