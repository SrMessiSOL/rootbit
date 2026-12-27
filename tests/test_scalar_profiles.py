"""Compiler profile controls must be independent, opt-in and auditable."""
from itertools import product
import unittest

from rb.dispatch import bundle
from rb.compiler import compile_program
from rb.ir import encode_typed


SOURCE = """program schedule
checked integers
input tag:u8 sequence:u64 elapsed:i64
account run mut owned count:u64 start:i64
require sequence == run.count else 47
require elapsed >= run.start else 48
run.count = u64(elapsed - run.start)
accept
"""


class ScalarProfiles(unittest.TestCase):
    def test_v16_comparison_includes_control_calls(self):
        from scale.matrix.percolator import observe
        receipts = [("ok", None, b"wire", 5000, cu) for cu in (130, 110, 100)]
        self.assertEqual(observe("success", *receipts), (110, 100))
        with self.assertRaisesRegex(ValueError, "receipt"):
            observe("failure", *receipts[:2], ("ok", 5, b"wire", 5000, 100))
        with self.assertRaisesRegex(ValueError, "more CU"):
            observe("slower", *receipts[:2], (*receipts[1][:-1], 111))

    def test_strict_options_and_prerequisites(self):
        for option in ("compact_predicates", "signed_word", "reuse_literals"):
            with self.subTest(option=option), self.assertRaises(ValueError):
                bundle([(1, SOURCE)], typed_ranges=True, register_alloc=True, **{option: 1})
        for ranges, allocation in ((False, False), (True, False), (False, True)):
            options = dict(typed_ranges=ranges, register_alloc=allocation, reuse_literals=True)
            with self.assertRaisesRegex(ValueError, "literal"):
                bundle([(1, SOURCE)], **options)
            with self.assertRaisesRegex(ValueError, "literal"):
                compile_program(encode_typed(SOURCE)[0], **options)

    def test_outline_never_changes_for_literal_policy(self):
        routes = [(1, SOURCE)]
        options = dict(typed_ranges=True, register_alloc=True, outline=True)
        self.assertEqual(bundle(routes, **options), bundle(routes, **options,
                         compact_predicates=False, signed_word=False, reuse_literals=False))
        digests = set()
        for predicates, signed in product((False, True), repeat=2):
            profile = dict(options, compact_predicates=predicates, signed_word=signed)
            image = bundle(routes, **profile)
            self.assertEqual(image, bundle(routes, **profile, reuse_literals=True))
            digests.add(image)
        self.assertEqual(len(digests), 4)

    def test_renaming_does_not_change_code(self):
        for values in product((False, True), repeat=3):
            flags = dict(zip(("compact_predicates", "signed_word", "reuse_literals"), values))
            flags.update(register_alloc=True, typed_ranges=True, compact_math=True)
            self.assertEqual(bundle([(1, SOURCE)], **flags),
                             bundle([(1, SOURCE.replace("schedule", "queue"))], **flags))
