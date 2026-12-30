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
            replay = certify(path, against=out, compact=compact)[1]
            self.assertEqual(report["claims"], replay["claims"])
            self.assertEqual(report["status"], replay["status"])
            self.assertEqual(report["elf_sha256"], replay["elf_sha256"])
            # Refutations can have multiple equally valid solver witnesses.
            # Require identical proof outcomes, not a particular model.
            if report["status"] == "proved":
                self.assertEqual(report, replay)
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
        violation = report["counterexamples"]["Effect"]
        self.assertNotEqual(violation["actual"]["right.balance"],violation["expected"]["right.balance"])

    def test_four_accounts_and_independent_permissions(self):
        source = REGISTRY.replace("account operator signer revision:u64",
            "account operator signer revision:u64\naccount ceiling owned maximum:u64")
        source = source.replace("require requested == operator.revision else 30",
            "require requested == operator.revision else 30\nrequire requested <= ceiling.maximum else 32")
        rule = REGISTRY_RULE.replace("account operator signer revision:u64",
            "account operator signer revision:u64\naccount ceiling owned maximum:u64")
        rule = rule.replace("allow requested == operator.revision",
            "allow requested == operator.revision\nallow requested <= ceiling.maximum")
        rule = rule.replace("keep policy.limit operator.revision","keep policy.limit operator.revision ceiling.maximum")
        report = self.verify(source,rule)
        self.assertEqual(report["status"],"proved",report)
        from rb import ir
        from rb.checks.promises import PROFILE, establish
        from rb.checks.promise_spec import parse
        from rb.compiler import compile_program
        from rb.language import Program
        declared = Program(ir.encode(source))
        changed = ir.encode(source.replace("operator signer","operator"))
        result = establish(declared,compile_program(changed,**PROFILE)[0],parse(rule.encode())[2])
        self.assertEqual(result["claims"]["OnlyIf"],"refuted")
        self.assertFalse(result["counterexamples"]["OnlyIf"]["permissions"]["operator.signer"])

    def test_unsupported_or_mismatched_layout_fails_closed(self):
        for bad in (MOVE_RULE.replace("right mut owned","right owned"),
                    MOVE_RULE.replace("balance:u64","balance:u8"),
                    MOVE_RULE.replace("right mut owned balance:u64","left mut owned balance:u64")):
            with self.assertRaises(ValueError):
                self.verify(MOVE,bad)


if __name__ == "__main__":
    unittest.main()
