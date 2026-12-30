"""Exact binary promises for pure native functions, including nested calls."""
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack, pack
from tempfile import TemporaryDirectory
import unittest

from rb.checks.promises import certify
from rb.checks.promise_vm import execute as symbolic_execute
from rb.branches import word
from test_compact_families import execute as vm_execute

MAX = (1 << 64) - 1
REGISTER = """program registry
checked integers
input sequence:u64 stamp:u64
account state signer mut owned following:u64 next_stamp:u64
native fn advance(x:u64) -> u64 = x + 1
native fn advance_twice(y:u64) -> u64 = advance(y) + 1
state.following = advance_twice(sequence)
state.next_stamp = advance(stamp)
accept
"""
REGISTER_RULE = """source case.root
input sequence:u64 stamp:u64
account state signer mut owned following:u64 next_stamp:u64
allow sequence <= 18446744073709551613
allow stamp <= 18446744073709551614
set state.following = sequence + 2
set state.next_stamp = stamp + 1
"""
CAPACITY = """program capacity
checked integers
input qty:u64
account ledger signer mut owned used:u64
account policy owned limit:u64
native fn add_quantity(a:u64, b:u64) -> u64 = a + b
require qty <= policy.limit else 721
ledger.used = add_quantity(ledger.used, qty)
accept
"""
CAPACITY_RULE = """source case.root
input qty:u64
account ledger signer mut owned used:u64
account policy owned limit:u64
allow qty <= policy.limit
allow ledger.used + qty <= 18446744073709551615
set ledger.used = ledger.used + qty
keep policy.limit
"""


class NativeCalls(unittest.TestCase):
    def proof(self, source, rule, compact=False):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"case.root").write_text(source)
            contract = root/"case.promise"
            contract.write_text(rule)
            image, report = certify(contract, compact=compact)
            self.assertEqual(report["elf_sha256"],sha256(image).hexdigest())
            self.assertTrue(any(op == 0x85 and pair == 16 for op,pair,_,_ in
                                iter_unpack("<BBhi",image[120:])), "fixture must emit an actual local call")
            exact = root/"case.elf"
            exact.write_bytes(image)
            self.assertEqual(report["claims"],certify(contract,against=exact,compact=compact)[1]["claims"])
            print("Exact call ELF",source.splitlines()[0],report["elf_sha256"],report["claims"])
            return image,report

    def test_nested_native_calls_and_vm_boundary(self):
        for compact in (False,True):
            image,report = self.proof(REGISTER,REGISTER_RULE,compact=compact)
            self.assertEqual(report["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved"),report)
            initial = pack("<QQ",43,71)
            for seq,stamp in ((0,0),(MAX-2,MAX-1),(MAX-1,0),(0,MAX)):
                got,_ = vm_execute(image,pack("<QQ",seq,stamp),initial)
                if seq <= MAX-2 and stamp < MAX:
                    self.assertEqual(got[:2],(None,pack("<QQ",seq+2,stamp+1)))
                else:
                    self.assertIn("Custom(11)",got[0])
                    self.assertEqual(got[1],initial)

    def test_independent_multi_account_effect(self):
        _,report = self.proof(CAPACITY,CAPACITY_RULE)
        self.assertEqual(report["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved"),report)
        _,wrong = self.proof(CAPACITY,CAPACITY_RULE.replace("set ledger.used = ledger.used + qty","keep ledger.used"))
        self.assertEqual(wrong["claims"]["Effect"],"refuted")

    def test_local_call_stack_isolation_and_register_restore(self):
        # r6=3, caller slot=7; callee writes its private slot=9 and
        # overwrites r6=4. Caller must retain both originals.
        code = [(0xb7,6,0,3),(0xb7,2,0,7),(0x7b,0x2a,-8,0),
                (0x85,0x10,0,4),(0x79,0xa2,-8,0),(0x0f,0x62,0,0),
                (0xbf,0x20,0,0),(0x95,0,0,0),
                (0xb7,6,0,4),(0xb7,2,0,9),(0x7b,0x2a,-8,0),
                (0xb7,0,0,0),(0x95,0,0,0)]
        import z3 as z
        paths = list(symbolic_execute(code,{}, {},local_calls=True))
        self.assertEqual(len(paths),1)
        self.assertTrue(z.is_true(z.simplify(paths[0][1] == word(10))))
        self.assertNotIn((11,-8,8),paths[0][2])
        with self.assertRaisesRegex(ValueError,"unsupported external or local call"):
            list(symbolic_execute(code,{},{}))
        external = list(code)
        external[3] = (0x85,0,0,4)
        with self.assertRaisesRegex(ValueError,"unsupported external or local call"):
            list(symbolic_execute(external,{}, {},local_calls=True))


if __name__ == "__main__":
    unittest.main()
