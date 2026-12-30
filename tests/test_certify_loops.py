"""Bounded native sBPF loops: no feasible path may be silently truncated."""
from hashlib import sha256
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from rb.checks.promises import certify

COUNT = """program count
checked integers
input n:u64
account sensor signer mut owned tally:u64
for i in 0..n limit 4
    sensor.tally = sensor.tally + 1
done
accept
"""
COUNT_RULE = """source case.root
input n:u64
account sensor signer mut owned tally:u64
allow n <= 4
allow sensor.tally + n <= 18446744073709551615
set sensor.tally = sensor.tally + n
"""
PAY = """program installments
checked integers
input amount:u64
account left signer mut owned balance:u64
account right mut owned balance:u64
for i in 0..3
    left.balance = left.balance - amount
    right.balance = right.balance + amount
done
accept
"""
PAY_RULE = """source case.root
input amount:u64
account left signer mut owned balance:u64
account right mut owned balance:u64
allow left.balance >= 3 * amount
allow right.balance + 3 * amount <= 18446744073709551615
set left.balance = left.balance - 3 * amount
set right.balance = right.balance + 3 * amount
"""


class NativeLoopPromises(unittest.TestCase):
    def verify(self, source, rule, budget, compact=False):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"case.root").write_text(source)
            path = root/"case.promise"
            path.write_text(rule)
            image, report = certify(path, compact=compact, back_edge_limit=budget)
            self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
            self.assertEqual(report["proof_back_edge_limit"], budget)
            self.assertTrue(report["profile"]["native_loops"])
            from rb.checks.promise_vm import BRANCH
            self.assertTrue(any(off < 0 and (op == 5 or (op & ~8) in BRANCH)
                                for op,_,off,_ in struct.iter_unpack("<BBhi",image[120:])))
            out = root/"case.elf"
            out.write_bytes(image)
            same = certify(path, against=out, compact=compact, back_edge_limit=budget)[1]
            self.assertEqual(same["claims"], report["claims"])
            print("Exact bounded-loop ELF", source.splitlines()[0], report["elf_sha256"],
                  report["claims"], "back edges",budget)
            return report

    def test_symbolic_bound_and_constant_multi_account_loop(self):
        for source,rule,budget in ((COUNT,COUNT_RULE,4),(PAY,PAY_RULE,3)):
            with self.subTest(program=source.splitlines()[0]):
                report = self.verify(source,rule,budget)
                self.assertEqual(report["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved"),report)

    def test_underbound_never_returns_a_certificate(self):
        for source,rule in ((COUNT,COUNT_RULE),(PAY,PAY_RULE)):
            with self.assertRaisesRegex(ValueError,"exceeds backward-edge budget"):
                self.verify(source,rule,0)

    def test_incorrect_loop_poststate_is_refuted(self):
        report = self.verify(COUNT,COUNT_RULE.replace("set sensor.tally = sensor.tally + n","keep sensor.tally"),4)
        self.assertEqual(report["claims"]["Effect"],"refuted")


if __name__ == "__main__":
    unittest.main()
