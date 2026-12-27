"""Admit a word shortcut only after matching every limb, guard and use."""
import ast
from itertools import product
from struct import pack
import unittest

from rb import ir, opt
from rb.checked_wide import specialize
from rb.compiler import Compiler
from rb.dispatch import bundle
from rb.language import Program
from rb.native_facts import expression_slots
from test_compact_families import LiteSVM, execute, word


BASE = """program units
checked integers
input tag:u8 x:u64 y:u64 d:u64
account state signer mut owned amount:u64
{actions}
accept
"""
DIRECT = BASE.format(actions="state.amount = u64(u128(x) * u128(y) / u128(d))")
NAMED = BASE.format(actions="""let area:u128 = u128(x) * u128(y)
state.amount = u64(area / u128(d))""")
WORDS = BASE.replace("amount:u64", "amount:u128").format(
    actions="state.amount = u128(x) * u128(y)")


def build(source, enabled=True):
    c = Compiler(Program(ir.encode(source)), True)
    c.typed_ranges = enabled
    c.compact_math = c.register_alloc = True
    return c, c.build()[0]


def first(program, head):
    return next(i for i, (_, words) in enumerate(program.body) if words[0] == head)


class CheckedIR(unittest.TestCase):
    def test_only_complete_product_and_original_errors(self):
        def lowered(p, protected=()):
            rows, skipped = specialize(p, set(protected))
            self.assertEqual(len(rows), len(p.body))
            return [ast.unparse(w[-1]) for _, w in rows if w[0] == "let"
                    and isinstance(w[-1], ast.Call) and w[-1].func.id == "muldiv"]

        p = Program(ir.encode(DIRECT))
        self.assertEqual(lowered(p), ["muldiv(x, y, d)"])
        i = first(p, "require")
        self.assertFalse(lowered(p, [p.body[i][0]]))
        p.body[i][1][-1] = "726"
        self.assertFalse(lowered(p))
        p = Program(ir.encode(DIRECT))
        p.body[1][1][-1].left.right.value = (1 << 32) - 1
        self.assertFalse(lowered(p))
        p = Program(ir.encode(DIRECT))
        p.functions["muldiv"] = (["a"], ast.Name("a", ast.Load()))
        self.assertFalse(lowered(p))

    def test_bad_target_stays_with_the_normal_identifier_validator(self):
        for enabled in (False, True):
            p = Program(ir.encode(DIRECT))
            p.body[1][1][1] = "__rbi_?"
            compiler = Compiler(p, True)
            compiler.typed_ranges = enabled
            with self.assertRaisesRegex(ValueError, "invalid or reserved name"):
                compiler.build()

    def test_live_temporary_blocks_fusion(self):
        p = Program(ir.encode(DIRECT))
        temp = p.body[1][1][1]
        p.body.insert(-1, (200, ["let", "copy", "=", ast.Name(temp, ast.Load())]))
        _, skipped = specialize(p, set())
        self.assertFalse(skipped.intersection(range(1, 6)))

    def test_estimates_count_wide_literals_and_spills(self):
        cost = lambda s: expression_slots(ast.parse(s, mode="eval").body)
        self.assertEqual(cost("x + 1"), 2)
        self.assertEqual(cost("x + 4294967296"), 4)
        self.assertGreater(cost("x + (y + z)"), cost("(x + y) + z"))
        easy = BASE.format(actions="""native fn convert(n:u64) -> u64 = ((n / 2 + 1) / 2 + 1) / 2
state.amount = convert(x)""")
        self.assertFalse(build(easy)[0].leaves)
        costly = easy.replace("n / 2 + 1", "n / 2 + 4294967296").replace(
            "/ 2 + 1)", "/ 2 + 4294967296)")
        self.assertTrue(build(costly)[0].leaves)


@unittest.skipIf(LiteSVM is None, "solders required")
class CheckedExecution(unittest.TestCase):
    def test_shared_ratio_and_word_paths(self):
        for source in (DIRECT, NAMED):
            c, image = build(source)
            self.assertEqual(c.ratios, {"muldiv"})
            _, control = build(source, False)
            self.assertLess(len(image), len(control))
            for x, y, d in ((3, 7, 2), (opt.MAX, opt.MAX, opt.MAX)):
                message = pack("<BQQQ", 0, x, y, d)
                (a, before), (b, after) = [execute(img, message, bytes(8)) for img in (control, image)]
                self.assertEqual(a, b)
                self.assertEqual(b[:2], (None, pack("<Q", x*y//d)))
                self.assertLess(after, before)
            limited = source.replace("account state signer mut owned amount:u64",
                                     "account state signer mut owned amount:u64\n"
                                     "require x <= 255 else 716\nrequire y <= 255 else 717")
            small, inline = build(limited)
            self.assertFalse(small.ratios)
            self.assertLess(len(inline), len(image))
            for d in (0, 1, 7):
                msg = pack("<BQQQ", 1, 255, 255, d)
                receipt = execute(inline, msg, bytes(8))[0]
                if d:
                    self.assertEqual(receipt[:2], (None, pack("<Q", 65025//d)))
                else:
                    self.assertIn("Custom(11)", receipt[0])

    def test_full_product_keeps_both_words(self):
        _, image = build(WORDS)
        _, control = build(WORDS, False)
        self.assertLess(len(image), len(control))
        values = (0, 1, (1 << 32)-1, 1 << 32, (1 << 63)+1, opt.MAX)
        for x, y in product(values, repeat=2):
            data = pack("<BQQQ", 0, x, y, 0)
            a, b = [execute(img, data, bytes(16)) for img in (control, image)]
            self.assertEqual(a[0], b[0])
            self.assertEqual(b[0][:2], (None, word(x*y)))
            self.assertLess(b[1], a[1])

    def test_immediate_narrowing_and_division(self):
        for operation in ("*", "/", "%"):
            src = BASE.format(actions=f"state.amount = u64(u128(x) {operation} u128(y))")
            _, image = build(src)
            _, control = build(src, False)
            for x, y in ((0, 0), (opt.MAX, 1), (opt.MAX, 2), (15, 4)):
                data = pack("<BQQQ", 1, x, y, 0)
                a, b = [execute(img, data, bytes(8)) for img in (control, image)]
                self.assertEqual(a[0], b[0])

    def test_linking_multiple_shared_handlers(self):
        routes = [(1, DIRECT), (2, NAMED.replace("program units", "program area"))]
        image = bundle(routes, typed_ranges=True, compact_math=True, register_alloc=True)
        for tag in (1, 2):
            msg = pack("<BQQQ", tag, opt.MAX, opt.MAX, opt.MAX)
            self.assertEqual(execute(image, msg, bytes(8))[0][:2], (None, bytes([255])*8))
