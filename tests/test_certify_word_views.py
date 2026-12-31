"""Independent fixed-region proofs with a whole warehouse record."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import z3
from rb.dispatch import bundle
from rb.checks.promises import certify, certify_linked
from rb.checks.promise_spec import expression


SOURCE = """program warehouse
checked integers
input tag:u8
account bin signer mut owned count:u64 slots:opaque32 audit:u64
require tag == 73 else 101
require bin.count > 0 else 102
bin.count = 0
for i in 0..4
    store64(bin.slots, i * 8, 0)
done
accept
"""
RULE = """source warehouse.root
input tag:u8
account bin signer mut owned count:u64 slots:words32 audit:u64
allow tag == 73
allow bin.count > 0
set bin.count = 0
clear_words bin.slots
keep bin.audit
"""
OPTIONS = dict(decode_first=True, compact_scan=True, long_dispatch=True,
               typed_ranges=True, register_alloc=True, compact_predicates=True)


class RegionProofs(unittest.TestCase):
    def proof(self, implementation=SOURCE, rule=RULE, linked=True):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "warehouse.root").write_text(SOURCE if linked else implementation)
            promise = root / "warehouse.promise"
            promise.write_text(rule)
            if linked:
                image = root / "bundle.elf"
                image.write_bytes(bundle([(73, implementation)], **OPTIONS))
                return certify_linked(promise, image, selector=73)[1]
            return certify(promise, back_edge_limit=8)[1]

    def test_complete_region_in_both_elfs(self):
        for linked in (False, True):
            result = self.proof(linked=linked)
            self.assertEqual(result["claims"], dict(OnlyIf="proved", Works="proved", Effect="proved"), result)
            self.assertEqual(result["fixed_word_views"], {"bin.slots": 32})

    def test_wrong_last_word_and_preservation_refuted(self):
        wrong = SOURCE.replace("0..4", "0..3")
        self.assertEqual(self.proof(wrong)["claims"]["Effect"], "refuted")
        self.assertEqual(self.proof(rule=RULE.replace("clear_words", "keep_words"))["claims"]["Effect"], "refuted")

    def test_invalid_or_undeclared_region_rejected(self):
        for rule in (RULE.replace("words32", "words24"),
                     RULE.replace("words32", "words31"),
                     RULE.replace("words32", "opaque32"),
                     RULE.replace("clear_words bin.slots", "")):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                self.proof(rule=rule)

    def test_constant_width_exact_unsigned_arithmetic(self):
        x = z3.BitVec("x", 64)
        text = "(10000 + x) * (5 * x + (12 * x * x + 9999) // 10000)"
        value, defined = expression(text, {"x": x})
        for n in (0, 1, 1500, 2**64-1):
            at = z3.BitVecVal(n, 64)
            actual = z3.simplify(z3.substitute(value, (x, at))).as_long()
            self.assertTrue(z3.is_true(z3.simplify(z3.substitute(defined, (x, at)))))
            self.assertEqual(actual, (10000+n)*(5*n+(12*n*n+9999)//10000))
        value, defined = expression("0 - x", {"x": x})
        self.assertTrue(z3.is_true(z3.simplify(z3.substitute(defined, (x, z3.BitVecVal(0, 64))))))
        self.assertTrue(z3.is_false(z3.simplify(z3.substitute(defined, (x, z3.BitVecVal(1, 64))))))
