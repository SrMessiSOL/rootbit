"""Declared multi-account promises over exact synthetic sBPF binaries."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from rb.checks.promises import certify

MOVE = """program move
checked integers
input qty:u64
account left signer mut owned balance:u64
account right mut owned balance:u64
require qty > 0 else 30
require qty <= left.balance else 31
require right.balance <= 18446744073709551615 - qty else 32
left.balance = left.balance - qty
right.balance = right.balance + qty
accept
"""
MOVE_RULE = """source case.root
input qty:u64
account left signer mut owned balance:u64
account right mut owned balance:u64
allow qty > 0
allow qty <= left.balance
allow right.balance + qty <= 18446744073709551615
set left.balance = left.balance - qty
set right.balance = right.balance + qty
"""
REGISTRY = """program registry
checked integers
input requested:u64
account state mut owned version:u64
account policy owned limit:u64
account operator signer revision:u64
require requested == operator.revision else 30
require state.version < policy.limit else 31
state.version = state.version + 1
accept
"""
REGISTRY_RULE = """source case.root
input requested:u64
account state mut owned version:u64
account policy owned limit:u64
account operator signer revision:u64
allow requested == operator.revision
allow state.version < policy.limit
set state.version = state.version + 1
keep policy.limit operator.revision
"""


class MultiAccountPromises(unittest.TestCase):
    def verify(self, source, rule, *, compact=False):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"case.root").write_text(source)
            path = root/"case.promise"
            path.write_text(rule)
            image, report = certify(path, compact=compact)
            self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
            out = root/"case.elf"
            out.write_bytes(image)
            self.assertEqual(report, certify(path, against=out, compact=compact)[1])
            return report

    def test_two_independent_programs(self):
        for source,rule in ((MOVE,MOVE_RULE),(REGISTRY,REGISTRY_RULE)):
            for compact in (False,True):
                with self.subTest(program=source.splitlines()[0], compact=compact):
                    result = self.verify(source,rule,compact=compact)
                    self.assertEqual(result["status"],"proved",result)
                    self.assertEqual(result["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved"))
                    print("Exact fixed-account ELF",source.splitlines()[0],result["elf_sha256"],result["claims"])

    def test_wrong_post_state_is_refuted(self):
        wrong = MOVE_RULE.replace("set right.balance = right.balance + qty","keep right.balance")
        report = self.verify(MOVE,wrong)
        self.assertEqual(report["status"],"refuted")
        self.assertEqual(report["claims"]["Effect"],"refuted")

    def test_unsupported_or_mismatched_layout_fails_closed(self):
        for bad in (MOVE_RULE.replace("right mut owned","right owned"),
                    MOVE_RULE.replace("balance:u64","balance:u8"),
                    MOVE_RULE.replace("right mut owned balance:u64","left mut owned balance:u64")):
            with self.assertRaises(ValueError):
                self.verify(MOVE,bad)


if __name__ == "__main__":
    unittest.main()
