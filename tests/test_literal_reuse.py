"""Reuse an immediate only while its exact bits still occupy a register.

Keep the default byte stable. Freeze shared code before shortening callers.
Preserve protected writes and both halves of a literal at any interior entry.
Forget constants at labels, calls, unknown effects and register changes.
A late application rejection must retain its error and undo prior writes.
"""
from importlib.util import find_spec
from struct import pack
import unittest

from rb import registers
from rb.dispatch import bundle
from rb.sbpf import Assembler, FP
from test_compact_families import LiteSVM, execute


BIG = (1 << 63) + 17


def block():
    c = Assembler()
    c.ratios, c.verify_all = set(), False
    c.sections, c.write_sections = [], []
    c.register_alloc = c.typed_ranges = c.reuse_literals = True
    return c


class LiteralReuse(unittest.TestCase):
    def test_dispatch_policy(self):
        for alloc, ranges, flag in ((True, True, 1), (False, True, True), (True, False, True)):
            with self.assertRaisesRegex(ValueError, "literal reuse"):
                bundle([], register_alloc=alloc, typed_ranges=ranges, reuse_literals=flag)

    def test_requires_both_policies_and_preserves_outline_selection(self):
        for disabled in ("register_alloc", "typed_ranges", "reuse_literals", "outlining", None):
            with self.subTest(policy=disabled):
                c = block()
                if disabled:
                    setattr(c, disabled, disabled == "outlining")
                c.const(2, BIG)
                c.const(2, BIG)
                before = list(c.insns)
                registers.allocate(c)
                self.assertEqual(c.insns, before if disabled else before[:2])

    def test_exact_halves_and_distinct_destinations(self):
        c = block()
        c.const(2, BIG)
        c.const(3, BIG)
        c.const(2, BIG + 1)
        c.const(3, BIG)
        c.const(3, BIG - (1 << 32))
        c.const(3, 17)
        before = list(c.insns)
        registers.reuse_literals(c)
        self.assertEqual(c.insns[2][:5], (0xbf, 3, 2, 0, 0))
        self.assertEqual(c.insns[:2] + c.insns[3:], before[:2] + before[4:6] + before[8:])

    def test_store_and_fallthrough_leave_registers_intact(self):
        c = block()
        c.const(2, -1)
        c.const(3, BIG)
        c.store(FP, -8, 2)
        c.check("==", 5, 7, 701)
        c.const(2, -1)
        c.const(3, BIG)
        before = list(c.insns)
        registers.reuse_literals(c)
        self.assertEqual(c.insns, before[:-3])

    def test_invalidation(self):
        for reason, change in (
                ("join", lambda c: c.mark("merge")),
                ("call", lambda c: c.emit(0x85)),
                ("unknown", lambda c: c.emit(0x87, 5)),
                ("read", lambda c: c.load(2, FP, -8)),
                ("alu", lambda c: c.alu("+", 2, 1)),
                ("copy", lambda c: c.mov(2, 3)),
                ("literal", lambda c: c.const(2, -1))):
            with self.subTest(reason=reason):
                c = block()
                c.const(2, BIG)
                change(c)
                c.const(2, BIG)
                before = list(c.insns)
                registers.reuse_literals(c)
                self.assertEqual(c.insns, before)

    def test_protected_words_and_alternate_entries(self):
        for pos in (2, 3):
            for entry in (True, False):
                with self.subTest(pos=pos, entry=entry):
                    c = block()
                    c.const(2, BIG)
                    c.const(2, BIG)
                    if entry:
                        c.labels["alternate"] = pos
                    else:
                        c.sections = [("write", pos), ("end", pos + 1)]
                        c.write_sections = [(0, 1)]
                    before = list(c.insns)
                    registers.reuse_literals(c)
                    self.assertEqual(c.insns, before)

    def test_relocate_loop_and_keep_protected_interval(self):
        c = block()
        c.const(2, BIG)
        c.mark("loop")
        c.const(2, BIG)
        c.const(2, BIG)
        c.const(2, BIG)
        c.sections = [("write", 6), ("end", 8)]
        c.write_sections = [(0, 1)]
        c.const(2, BIG)
        c.repeat_bounds[10] = 3
        c.branch("!=", 4, 0, "loop")
        before = list(c.insns)
        registers.reuse_literals(c)
        self.assertEqual(c.insns, before[:4] + before[6:])
        self.assertEqual(c.labels, {"loop": 2})
        self.assertEqual(c.repeat_bounds, {8: 3})
        self.assertEqual(c.sections, [("write", 4), ("end", 6)])

    @unittest.skipUnless(LiteSVM, "requires LiteSVM")
    def test_signed_receipt_and_late_rollback(self):
        source = f"""program limits
checked integers
input tag:u8 qty:u64
account state signer mut owned low:u64 high:u64
require qty <= {BIG} else 700
state.low = {BIG}
state.high = {BIG}
require qty > 0 else 701
accept
"""
        routes = [(7, source)]
        options = dict(decode_first=True, register_alloc=True, typed_ranges=True)
        base = bundle(routes, **options)
        self.assertEqual(base, bundle(routes, **options, reuse_literals=False))
        compact = bundle(routes, **options, reuse_literals=True)
        self.assertLess(len(compact), len(base))
        self.assertEqual(bundle(routes, **options, outline=True),
                         bundle(routes, **options, outline=True, reuse_literals=True))
        for qty, error in ((0, 701), (1, None), (BIG, None), (BIG + 1, 700)):
            with self.subTest(qty=qty):
                initial = pack("<QQ", 3, 5)
                (a, cost), (b, after) = (execute(elf, pack("<BQ", 7, qty), initial)
                                          for elf in (base, compact))
                self.assertEqual(a, b)
                self.assertLessEqual(after, cost)
                if error is None:
                    self.assertEqual(a[:2], (None, pack("<QQ", BIG, BIG)))
                else:
                    self.assertIn(f"Custom({error})", a[0])
                    self.assertEqual(a[1], initial)


@unittest.skipUnless(LiteSVM and find_spec("z3"), "requires LiteSVM and Z3")
class CompactCallers(unittest.TestCase):
    def paired(self, routes, *, numeric=False, **options):
        from tools.check_bundle import check_bundle
        variants = []
        for enabled in (False, True):
            policy = dict(typed_ranges=True, register_alloc=True, outline=True,
                          reuse_literals=enabled, **options)
            image = bundle(routes, **policy)
            report = check_bundle(routes, image, numeric=numeric, reads=not numeric, **policy)
            flow = report["flow"]
            entries = flow["shared_entries"]
            self.assertTrue(entries)
            if numeric:
                for handler in report["handlers"]:
                    site, = handler["numeric_sites"]
                    self.assertIn(site["nested_callee"], entries)
            else:
                self.assertTrue(all(h["sites"] and h["scalar_reads"] for h in report["handlers"]))
            # Calls in the dispatcher target handler starts. Compare the
            # ordered shared call destinations relative to the shared tail.
            targets = [dst - entries[0] for _, dst in sorted(flow["calls"]) if dst in entries]
            self.assertTrue(targets)
            variants.append((image, targets, image[120 + 8 * entries[0]:]))
        before, after = variants
        self.assertLess(len(after[0]), len(before[0]))
        self.assertEqual(before[1:], after[1:])
        return before[0], after[0]

    def test_nested_numeric_callers(self):
        from test_nested_calls import cases, routes
        from test_shared_calls import replay
        programs = []
        for tag, source in routes(True):
            # Distinct pairs prevent the new literals from becoming a helper.
            seed = (f"let ua:u64 = {BIG + tag}\nlet ub:u64 = {BIG + tag}\n"
                    "require start != ua else 600\nrequire start != ub else 601\n")
            programs.append((tag, source.replace("let selected:", seed + "let selected:")))
        images = self.paired(programs, numeric=True, nested=True, long_dispatch=True)
        for initial, messages, error, expected in cases(True):
            (a, cost), (b, after) = (replay(im, initial, messages, 1) for im in images)
            self.assertEqual(a, b)
            self.assertEqual(a[1].data, expected)
            if error is None:
                self.assertIsNone(a[0])
            else:
                self.assertEqual(a[0][0], len(messages) - 1)
                self.assertIn(f"Custom({error})", a[0][1])
            self.assertLessEqual(after, cost)

    def test_dynamic_read_and_protected_write(self):
        from test_bundle_frames import ADD, REMOVE
        from test_shared_calls import replay
        routes = []
        for tag, text in enumerate((ADD, REMOVE), 1):
            seed = (f"let a:u64 = {BIG + tag}\nlet b:u64 = {BIG + tag}\n"
                    "require amount != a else 600\nrequire amount != b else 601\n")
            text = text.replace("var sum:", seed + "var sum:")
            guard = "let historic:u64 = load64(gate, 48)\nrequire historic == gate.total else 650\n"
            routes.append((tag, text.replace("require amount >", guard + "require amount >")))
        images = self.paired(routes, repeats=True, decode_first=True, nested=True)
        initial = pack("<9Q", 1, 2, 3, 4, 5, 6, 60, 2, 3)
        # Removing first leaves total below the sum, so the second instruction
        # must reject early, before reaching the out-of-bounds store.
        for tag, total, error in ((1, 28, 13), (2, 14, 42)):
            first = pack("<BQQ", tag, 8, 7)
            for messages in ([first], [first, pack("<BQQ", tag, 9, 7)]):
                (a, cost), (b, after) = (replay(im, initial, messages, 1) for im in images)
                self.assertEqual(a, b)
                self.assertLessEqual(after, cost)
                if len(messages) == 1:
                    self.assertIsNone(a[0])
                    self.assertEqual(a[1].data, initial[:48] + pack("<QQQ", total, 2, total))
                else:
                    self.assertEqual(a[0][0], 1)
                    self.assertIn(f"Custom({error})", a[0][1])
                    self.assertEqual(a[1].data, initial)
