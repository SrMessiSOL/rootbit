"""Independent dispatch check using the existing packed constant-product swap."""
from pathlib import Path
from struct import pack
import unittest

from rb.dispatch import bundle

try:
    from solders.account import Account
    from solders.compute_budget import set_compute_unit_limit
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.system_program import ID as SYSTEM
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ModuleNotFoundError as exc:
    if exc.name != "solders":
        raise
    LiteSVM = None

SOURCE = Path(__file__).resolve().parents[1] / "scale" / "swap.root"
TAG = 7
ERRORS = {"instruction": "InvalidInstructionData", "accounts": "NotEnoughAccountKeys",
          "mut.receipt": 75, "owner.receipt": 76, "size.receipt": 77, "signer.pool": 78}


def application(outline):
    # One curve implementation. Add the selector and the optional role in this adapter.
    short = SOURCE.read_text().replace("input amount:", "input tag:u8 amount:")
    head, sep, body = short.partition("require amount > 0")
    operation, accept, tail = body.rpartition("\naccept")
    if not sep or not accept or tail.strip():
        raise ValueError("review the swap adapter")
    long = (head + "account receipt mut owned max_input:u64 used:u64 paid:u64\n" +
            sep + operation + """
receipt.used = pool.used
receipt.paid = pool.paid
require receipt.used <= receipt.max_input else 79
accept
""")
    return bundle([(TAG, long), (TAG, short)], decode_first=True, allow_extra_accounts=True,
                  outline=outline, errors=ERRORS)


@unittest.skipIf(LiteSVM is None, "solders required")
class SwapDispatch(unittest.TestCase):
    def test_swap(self):
        for outline in (False, True):
            binary = application(outline)
            for x, y, amount, fee in ((1000, 2000, 100, 0), (100000, 200000, 1000, 25),
                                      (101, 1000, 3, 5), (2**40, 2**48, 1000000, 25)):
                # Independent integer oracle. The fixture has no owner fee.
                net = amount - (max(1, amount * fee // 10000) if fee else 0)
                paid = y * net // (x + net)
                used = (x * y - 1) // (y - paid) + 1 - x + amount - net
                self.assertGreaterEqual((x + used) * (y - paid), x * y)
                self.assertTrue(0 < used <= amount)
                for case, error in (("short", None), ("long", None), ("suffix", None),
                                    ("late", "Custom(79)"), ("slippage", "Custom(6003)"),
                                    ("readonly", "Custom(75)"), ("foreign", "Custom(76)"),
                                    ("size", "Custom(77)"), ("unsigned", "Custom(78)"),
                                    ("malformed", "InvalidInstructionData"),
                                    ("missing", "NotEnoughAccountKeys"), ("tight", "budget")):
                    with self.subTest(outline=outline, amount=amount, case=case):
                        self.execute(binary, case, error, x, y, amount, fee, used, paid)

    def execute(self, binary, case, error, x, y, amount, fee, used, paid):
        vm = LiteSVM()
        payer, pool = (Keypair.from_seed(bytes([i]) * 32) for i in (101, 102))
        pid, receipt, extra = (Pubkey.from_bytes(bytes([i]) * 32) for i in (103, 104, 105))
        vm.add_program(pid, binary)
        vm.set_account(payer.pubkey(), Account(10**9, b"", SYSTEM))
        funds = 10**8
        ceiling = used - 1 if case == "late" else amount
        before = {
            pool.pubkey(): Account(funds, pack("<8Q", x, y, fee, 10000, 0, 0, 42, 47), pid),
            receipt: Account(funds, b"x" if case == "size" else pack("<3Q", ceiling, 42, 47),
                             SYSTEM if case == "foreign" else pid),
            extra: Account(funds, b"odd", pid),
        }
        for key, value in before.items():
            vm.set_account(key, value)
        msg = pack("<BQQ", TAG, amount, paid + int(case == "slippage"))
        roles = [AccountMeta(pool.pubkey(), case != "unsigned", True)]
        if case != "short":
            roles.append(AccountMeta(receipt, False, case != "readonly"))
        if case == "suffix":
            roles.append(AccountMeta(extra, False, False))
        if case in ("malformed", "missing"):
            roles = []
        if case == "malformed":
            msg = msg[:-1]
        limit = 500 if case == "tight" else 200000
        tx = Transaction.new_signed_with_payer(
            [set_compute_unit_limit(limit), Instruction(pid, msg, roles)], payer.pubkey(),
            [payer, pool] if roles and case != "unsigned" else [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        meta = result.meta() if failed else result
        self.assertEqual(vm.get_account(payer.pubkey()).lamports, 10**9 - meta.fee())
        self.assertFalse(any(meta.inner_instructions()))
        self.assertEqual(failed, error is not None, str(result.err()) if failed else case)
        if failed:
            if error == "budget":
                self.assertEqual(meta.compute_units_consumed(), limit)
                self.assertRegex(str(result.err()), "ComputationalBudgetExceeded|ProgramFailedToComplete")
            else:
                self.assertIn(error, str(result.err()))
        else:
            before[pool.pubkey()] = Account(
                funds, pack("<8Q", x + used, y - paid, fee, 10000, 0, 0, used, paid), pid)
            if case != "short":
                before[receipt] = Account(funds, pack("<3Q", ceiling, used, paid), pid)
        for key, expected in before.items():
            self.assertEqual(vm.get_account(key), expected)
