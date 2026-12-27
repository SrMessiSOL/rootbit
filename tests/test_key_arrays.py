"""A small key roster, independent of the token and finance fixtures."""
import unittest

from rb import ir
from rb.compiler import Compiler
from rb.language import Program
from rb.collections import compact_branches

try:
    from solders.account import Account
    from solders.instruction import Instruction, AccountMeta
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
except ImportError:
    LiteSVM = None

BASE = """program roster
input i:u8 j:u8 keys:pubkey[3]
account team mut owned prefix:u8 members:pubkey[3] suffix:u8
"""
SCAN = """for k in 0..i limit 3
    require team.members[k] != team.members[2] else 89
done
"""
SWAP = """require team.members[i] == keys[j] else 88
team.members[i] = keys[i]
team.members[j] = team.members[i]
require team.members[i] == team.members[j] else 87
"""


def compiler(body, *, base=BASE, opt=True, native=True):
    return Compiler(Program(ir.encode(base + body + "accept\n", native_loops=native)), opt)


class KeyLayout(unittest.TestCase):
    def test_roles_and_types(self):
        for declaration, statement in [
            (BASE.replace(" mut", ""), "team.members[i] = keys[j]"),
            (BASE.replace(" owned", ""), "team.members[i] = keys[j]"),
            (BASE, "keys[i] = team.members[j]"),
            (BASE, "team.members[i] = i"),
            (BASE, "team.prefix = team.members[i]"),
            (BASE, "team.members[i] = keys[3]"),
            (BASE, "require keys[i] < team.members[j]"),
            (BASE, "require keys[i] == i"),
            (BASE, "team.members[i] = __rb24_key_at(keys__0,3,j)"),
        ]:
            with self.subTest(statement=statement), self.assertRaises(ValueError):
                compiler(statement+"\n", base=declaration).build()
        with self.assertRaisesRegex(ValueError, "indexed collection verification"):
            compiler(SWAP).build(verify_all=True)

    def test_enum_and_pda_boundaries(self):
        h = "program colors\nenum Color Red Blue\ninput i:u8 tags:u8[4]\naccount a mut owned n:u64\n"
        for native in (False, True):
            compiler("require tags[0] == Color.Red\nrequire tags[i] == Color.Blue\n",
                     base=h, native=native).build()
        pda = "program seeds\ninput i:u8 keys:pubkey[3]\naccount target\npda target = [keys[i]]\n"
        with self.assertRaisesRegex(ValueError, "indexed collection verification"):
            compiler("", base=pda).build(verify_all=True)

    def test_layout_rechecked_from_ir(self):
        c = compiler(SWAP)
        members = c.p.accounts["team"].fields
        members["members__1"] = members["members__0"]
        with self.assertRaisesRegex(ValueError, "noncontiguous"):
            c.build()

    def test_only_complete_families(self):
        header = ["input i:u8", "account c mut owned values:u64[4]", "require i < 4"]
        rows = [s for j in range(4) for s in (f"if i == {j}", f"c.values[{j}] = i", "end")]
        self.assertEqual(compact_branches(header + rows), header + ["c.values[i] = i"])
        nested = header + ["for j in 0..20000"] + rows + ["done"]
        self.assertEqual(compact_branches(nested), nested)
        for other in (header[:-1] + rows, header + rows[:-3],
                      header + rows[:4] + ["c.values[2] = i"] + rows[5:],
                      header + rows[:2] + ["else"] + rows[2:]):
            self.assertEqual(compact_branches(other), other)


@unittest.skipIf(LiteSVM is None, "requires solders")
class Roster(unittest.TestCase):
    def execute(self, image, i, j, members, keys, error, output=None):
        vm = LiteSVM()
        pid, team = (Pubkey.from_bytes(bytes([n])*32) for n in (91, 92))
        signer = Keypair.from_seed(bytes([93])*32)
        vm.airdrop(signer.pubkey(), 10**8)
        vm.add_program(pid, image)
        def record(items):
            return Account(10**8, b"B"+b"".join(items)+b"E", pid)
        vm.set_account(team, record(members))
        ix = Instruction(pid, bytes([i, j])+b"".join(keys), [AccountMeta(team, False, True)])
        tx = Transaction.new_signed_with_payer([ix], signer.pubkey(), [signer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        self.assertEqual(isinstance(result, FailedTransactionMetadata), error is not None, result)
        if error is not None:
            self.assertIn(f"Custom({error})", str(result.err()))
        self.assertEqual(vm.get_account(team), record(output or members))

    def test_dynamic_keys_and_aliases(self):
        a, b, c = (bytes(31)+bytes([k]) for k in range(3))
        for native in (False, True):
            image = compiler(SWAP, native=native).build()[0]
            self.execute(image, 0, 2, [a,b,c], [b,c,a], None, [b,b,b])
            self.execute(image, 2, 2, [a,b,c], [a,b,c], None)
            self.execute(image, 1, 0, [a,b,c], [a,b,c], 88)
            self.execute(image, 3, 0, [a,b,c], [a,b,c], 13)
            self.execute(image, 0, 255, [a,b,c], [a,b,c], 13)
            late = compiler("team.members[i] = keys[i]\nteam.members[j] = keys[i]\n",
                            native=native).build()[0]
            self.execute(late, 1, 3, [a,b,c], [b,c,a], 13)

    def test_arithmetic_after_eager_bounds(self):
        header = BASE.replace("members:pubkey[3]", "amounts:u64[12]")
        members = [bytes(32)]*3
        for native in (False, True):
            image = compiler("let v = (i / j) + team.amounts[i]\n",
                             base=header, native=native).build()[0]
            self.execute(image, 12, 0, members, members, 13)
            self.execute(image, 11, 0, members, members, 11)

    def test_checked_integer_layout_and_key_types(self):
        header = BASE.replace("input", "checked integers\ninput")
        a, b, c = (bytes(31)+bytes([k]) for k in range(3))
        for body, err in ((SWAP, None), (SCAN, None)):
            checked = compiler(body, base=header)
            checked.typed_ranges = checked.register_alloc = True
            image = checked.build()[0]
            self.execute(image, 0, 2, [a,b,c], [b,c,a], err,
                         [b,b,b] if body == SWAP else None)
            self.execute(image, 3, 0, [a,b,c], [b,c,a], 13 if body == SWAP else 89)
        for invalid in (header.replace("i:u8", "i:i64"), header.replace("owned", ""),
                        header.replace("i:u8", "i:u128")):
            with self.assertRaises(ValueError):
                compiler(SWAP, base=invalid).build()

    def test_prefix_matches_and_first_error(self):
        for opt in (False, True):
            image = compiler(SCAN, opt=opt).build()[0]
            for byte in (0, 8, 16, 31):
                a, b = bytes(32), bytes(byte)+b"x"+bytes(31-byte)
                keys = [b,b,a]
                for n, err in [(0, None), (2, None), (3, 89), (4, 13)]:
                    self.execute(image, n, 0, keys, keys, err)
            # A larger loop cap cannot be substituted for an array bound.
            image = compiler(SCAN.replace("limit 3","limit 4"), opt=opt).build()[0]
            self.execute(image, 4, 0, keys, keys, 89)
