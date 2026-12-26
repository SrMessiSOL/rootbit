import unittest
from pathlib import Path
from unittest.mock import patch
from rb import ir
from rb.numeric import Lower
from rb.semantics import analyze

SCALE = Path(__file__).resolve().parents[1] / "scale"


def program(body):
    return "program probe\nchecked integers\n" + body + "\naccept\n"


class SourceAnalysis(unittest.TestCase):
    def test_unused(self):
        for definition in [
            "fn bad(x:u16) -> u64 = x",
            "fn bad(x:u16) -> u16 = capture",
            "fn bad(x:u16) -> u16 = bad(x)",
            "fn bad(x:u16) -> u16 = nope(x)",
            "fn bad(x:u16) -> u16 = 65536",
            "fn bad(x:u16) -> u16\nreturn u64(x)\nendfn",
            "fn bad(x:u16) -> u16\nx = 1\nreturn x\nendfn",
            "struct Box n:u64\nfn Box.bad(mut self)\nself.n = u32(1)\nendfn",
            "fn bad(x:u64) -> u64\nif x > 0\nlet k:u64 = x\nend\nreturn k\nendfn",
            "native fn bad(x:u64) -> u64 = x + 18446744073709551616",
        ]:
            with self.subTest(definition=definition), self.assertRaises(ValueError):
                ir.encode(program(definition))

    def test_separation(self):
        for name in ("settlement", "temperature", "reserve", "rates", "../tests/data/v4/fees"):
            src = (SCALE / (name + ".root")).read_text()
            with patch.object(Lower, "bind", side_effect=AssertionError):
                result = analyze(src)
                self.assertTrue(result.entry.writes)
            with (
                patch.object(Lower, "expr", side_effect=AssertionError),
                patch.object(Lower, "statement", side_effect=AssertionError),
            ):
                blob, model = ir.encode_typed(src)
                self.assertIsNotNone(model.analysis.entry)
                self.assertEqual(model.analysis.entry.writes, result.entry.writes)

    def test_scopes(self):
        for text in [
            "let x:u64 = 1\nx = 2",
            "input n:u64\nn = 2",
            "account a owned x:u64\na.x = 1",
            "if 1 == 1\nelse\nelse\nend",
            "if 1 == 1\nlet t:u64 = 0\nend\nrequire t == 0",
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                analyze(program(text))

    def test_record_borrow(self):
        src = (SCALE / "indexed.root").read_text()
        model = analyze(src)
        self.assertEqual(model.borrows, ((12, 14, "state.entries", "e"),))
        self.assertEqual([s.op for s in model.entry.statements], ["with", "method", "endwith", "accept"])
        with self.assertRaisesRegex(ValueError, "requires existing lowering"):
            analyze("program unsupported\nchecked integers\nstruct T key:pubkey\naccept")
        for bad in [
            src.replace(" mut owned", " owned"),
            src.replace("endwith", "invoke(spl,[],[])\nendwith"),
            src.replace("endwith", "e.count = state.entries[i].count\nendwith"),
        ]:
            with self.assertRaises(ValueError):
                ir.encode(bad)

    def test_runtime_bound(self):
        src = program(
            "input count:u32\naccount result mut owned n:u64\nfor i in 0..count limit 32\nresult.n = result.n + i\ndone"
        )
        self.assertEqual(analyze(src).entry.statements[0].limit, 32)
        ir.encode(src)
        for bad in (
            src.replace("u32", "i32"),
            src.replace(" limit 32", ""),
            src.replace("limit 32", "limit 65536"),
        ):
            with self.assertRaises(ValueError):
                analyze(bad)

    def test_declaration_order(self):
        decl = 'callee system "11111111111111111111111111111111"'
        model = analyze(program(decl + "\naccount wallet mut"), False)
        self.assertFalse(model.fallback)
        self.assertIn("callee", [d.prefix[0] for d in model.declarations])
        with self.assertRaisesRegex(ValueError, "late declaration"):
            analyze(program("let n:u64 = 1\n" + decl), False)

    def test_block_lowering(self):
        text = program(
            "fn twice(x:u64) -> u64\nvar a:u64 = 0\nfor i in 0..2\na = a + x\ndone\nreturn a\nendfn\ninput n:u64\nlet y:u64 = twice(n) + twice(n)"
        )
        with patch.object(Lower, "statement", side_effect=AssertionError):
            from rb.compiler import compile_program

            compile_program(ir.encode(text))
            compile_program(ir.encode((SCALE / "swap.root").read_text()))

    def test_native_depth(self):
        source = "native fn f0(x:u64) -> u64 = x"
        for i in range(1, 9):
            source += f"\nnative fn f{i}(x:u64) -> u64 = f{i - 1}(x)"
        with self.assertRaisesRegex(ValueError, "depth"):
            ir.encode(program(source))
