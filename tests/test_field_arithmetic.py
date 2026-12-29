"""Bounds on physical field reads and the lifetime of account comparisons."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb import ir
from rb.checks.check_bundle import check_bundle
from rb.compiler import compile_program
from rb.dispatch import bundle
from test_compact_families import execute, LiteSVM
from test_owner_call import SOURCE as CALLBACK


DISPATCH = """program dispatch_units
checked integers
input tag:u8 qty:u64 allow:u8
account state signer mut owned source:u64 sent:u64
require qty <= state.source else 6203
state.sent = qty
state.source = state.source - qty
require allow == 1 else 6204
accept
"""
SENSOR = """program moisture
checked integers
input factor:u8 limit:u64
account gauge signer mut owned reading:u8 total:u64
let scaled:u64 = u64(gauge.reading) * u64(factor)
gauge.total = gauge.total + scaled
require gauge.total <= limit else 501
accept
"""
OPTS = dict(compact_math=True, register_alloc=True, typed_ranges=True, private_spills=True)
MAX = 2**64 - 1


class FieldProofs(unittest.TestCase):
    def test_policy_is_explicit_and_requires_typed_ranges(self):
        blob = ir.encode(DISPATCH)
        for opts in (dict(field_ranges=True), dict(**OPTS, field_ranges=1)):
            with self.assertRaises(ValueError):
                compile_program(blob, **opts)
            with self.assertRaises(ValueError):
                bundle([(5, DISPATCH)], **opts)
        self.assertEqual(compile_program(blob, **OPTS),
                         compile_program(blob, **OPTS, field_ranges=False))

    def test_capacity_guard_is_not_a_replacement_for_source_checks(self):
        source = DISPATCH.replace("state.sent = qty", "require qty <= state.source else 6205")
        asm = compile_program(ir.encode(source), **OPTS, field_ranges=True)[1]
        for code in (6203, 6205, 6204):
            self.assertIn(f"goto error_{code}\n", asm)
        self.assertNotIn("goto error_11\n", asm)

    def test_callback_ends_comparison_facts(self):
        # The response is obtained only after the external call. Keep the
        # arithmetic check even when this particular registry is read-only.
        source = CALLBACK.replace("let old:u64", "require reading <= registry.total else 39\nlet old:u64")
        source = source.replace("registry.total + reading", "registry.total - reading")
        asm = compile_program(ir.encode(source), **OPTS, field_ranges=True)[1]
        self.assertIn("goto error_39\n", asm)
        self.assertIn("goto error_11\n", asm)


@unittest.skipIf(LiteSVM is None, "solders required")
class FieldTransactions(unittest.TestCase):
    def replay(self, images, msg, before, after=None, error=None):
        control, candidate = [execute(image, msg, before) for image in images]
        self.assertEqual(candidate[0], control[0])
        self.assertLessEqual(candidate[1], control[1])
        if error is None:
            self.assertEqual(candidate[0][:2], (None, after))
        else:
            self.assertIn(f"Custom({error})", candidate[0][0])
            self.assertEqual(candidate[0][1], before)
        return control[1] - candidate[1]

    def pair(self, source):
        blob = ir.encode(source)
        return [compile_program(blob, field_ranges=enabled, **OPTS)[0] for enabled in (False, True)]

    def test_guard_survives_disjoint_write_and_linking(self):
        images = []
        routes = [(5, DISPATCH)]
        for enabled in (False, True):
            flags = dict(**OPTS, field_ranges=enabled, decode_first=True)
            image = bundle(routes, **flags)
            if find_spec("z3"):
                handler, = check_bundle(routes, image, direct_fields=True, **flags)["handlers"]
                self.assertEqual([f["field"] for f in handler["direct_fields"]], ["sent", "source"])
            images.append(image)
        self.assertLess(len(images[1]), len(images[0]))
        for available, qty in ((0, 0), (7, 4), (MAX, MAX)):
            saved = self.replay(images, pack("<BQB", 5, qty, 1), pack("<QQ", available, 11),
                                pack("<QQ", available-qty, qty))
            self.assertGreater(saved, 0)
        before = pack("<QQ", 7, 11)
        self.replay(images, pack("<BQB", 5, 8, 0), before, error=6203)
        self.replay(images, pack("<BQB", 5, 7, 0), before, error=6204)

    def test_byte_product_preserves_total_overflow_and_late_rollback(self):
        images = self.pair(SENSOR)
        self.assertLess(len(images[1]), len(images[0]))
        for reading, scale, total in ((0, 255, MAX), (7, 9, 4), (255, 255, MAX-65025)):
            saved = self.replay(images, pack("<BQ", scale, MAX), pack("<BQ", reading, total),
                                pack("<BQ", reading, total+reading*scale))
            self.assertGreater(saved, 0)
        self.replay(images, pack("<BQ", 255, 0), pack("<BQ", 255, MAX-65024), error=11)
        self.replay(images, pack("<BQ", 255, 65024), pack("<BQ", 255, 0), error=501)

    def test_snapshot_survives_a_write_but_the_field_must_be_read_again(self):
        source = """program snapshots
checked integers
input next_value:u64
account state signer mut owned source:u64 sent:u64
require state.source <= 100 else 801
let old:u64 = state.source
state.source = next_value
state.sent = old + 1
require old <= 100 else 802
state.source = state.source + 1
accept
"""
        images = self.pair(source)
        asm = compile_program(ir.encode(source), **OPTS, field_ranges=True)[1]
        self.assertIn("goto error_802\n", asm)
        before = pack("<QQ", 100, 0)
        saved = self.replay(images, pack("<Q", MAX-1), before, pack("<QQ", MAX, 101))
        self.assertGreater(saved, 0)
        self.replay(images, pack("<Q", MAX), before, error=11)
        self.replay(images, pack("<Q", MAX), pack("<QQ", 101, 0), error=801)

    def test_contradictory_snapshot_still_compiles_and_fails_in_order(self):
        source = """program guards
checked integers
input qty:u64
account state signer mut owned source:u64 sent:u64
require state.source != 0 else 101
let x:u64 = state.source
require x == 0 else 102
state.sent = qty / x
accept
"""
        images = self.pair(source)
        for value, expected in ((0, 101), (1, 102)):
            self.replay(images, pack("<Q", MAX), pack("<QQ", value, 0), error=expected)

    def test_divisor_proof_only_applies_on_the_true_edge(self):
        source = """program batches
checked integers
input units:u64
account state signer mut owned width:u64 count:u64
if state.width != 0
    state.count = units / state.width
else
    state.count = units % state.width
end
accept
"""
        images = self.pair(source)
        saved = self.replay(images, pack("<Q", 23), pack("<QQ", 7, 42), pack("<QQ", 7, 3))
        self.assertGreater(saved, 0)
        self.replay(images, pack("<Q", 23), pack("<QQ", 0, 42), error=11)

    def test_write_branch_and_loop_invalidate_capacity(self):
        # The first comparison succeeds. Each variation then makes the
        # balance too small, either immediately or on a loop backedge.
        for body in ("state.source = 0", "if allow == 1\n    state.source = 0\nend",
                     "for h in 0..2\n    state.source = state.source - qty\ndone"):
            with self.subTest(body=body):
                images = self.pair(DISPATCH.replace("state.sent = qty", body))
                self.replay(images, pack("<BQB", 5, 4, 1), pack("<QQ", 7, 11), error=11)

    def test_comparison_must_dominate_and_match_both_operands(self):
        guard = "require qty <= state.source else 6203"
        for other in ("require qty <= state.sent else 6203",
                      "require 1 <= state.source else 6203",
                      "if allow == 1\n    " + guard + "\nend"):
            with self.subTest(guard=other):
                images = self.pair(DISPATCH.replace(guard, other))
                self.replay(images, pack("<BQB", 5, 8, 0), pack("<QQ", 7, 11), error=11)

    def test_true_arm_and_immutable_operand(self):
        source = """program inventory
checked integers
input qty:u64
account state signer mut owned source:u64 sent:u64
if qty <= state.source
    state.source = state.source - qty
else
    state.sent = qty
end
accept
"""
        images = self.pair(source)
        plain = compile_program(ir.encode(source), optimize=False)[0]
        self.assertLess(len(images[1]), len(images[0]))
        for qty, remainder, sent in ((0, 7, 0), (4, 3, 0), (7, 0, 0), (8, 7, 8), (MAX, 7, MAX)):
            msg, before = pack("<Q", qty), pack("<QQ", 7, 0)
            savings = self.replay(images, msg, before, pack("<QQ", remainder, sent))
            self.assertEqual(execute(plain, msg, before)[0], execute(images[1], msg, before)[0])
            if qty <= 7:
                self.assertGreater(savings, 0)

    def test_mutable_guard_operand_cannot_outlive_reassignment(self):
        source = """program reservation
checked integers
input requested:u64 revised:u64
account state signer mut owned source:u64 sent:u64
var qty:u64 = requested
require qty <= state.source else 6203
qty = revised
state.sent = qty
state.source = state.source - qty
accept
"""
        images = self.pair(source)
        plain = compile_program(ir.encode(source), optimize=False)[0]
        before = pack("<QQ", 7, 0)
        for requested, revised, error in ((4, 7, None), (7, 8, 11), (8, 7, 6203)):
            msg = pack("<QQ", requested, revised)
            self.replay(images, msg, before, pack("<QQ", 0, 7), error)
            self.assertEqual(execute(plain, msg, before)[0], execute(images[1], msg, before)[0])
