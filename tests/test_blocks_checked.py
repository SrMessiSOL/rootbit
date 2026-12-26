import unittest
from rb import ir
from rb.compiler import Compiler
from rb.language import Program


def build(code):
    c = Compiler(Program(ir.encode("program blocks\nchecked integers\n" + code + "\naccept\n")))
    c.build()
    return c


class BlockTests(unittest.TestCase):
    def test_rejections(self):
        for src in [
            "native fn f(x:i64) -> u64 = x",
            "native fn f(x:u64) -> u64 = f(x)",
            "native fn f(x:u64) -> u64 = x + outside",
            "native fn f(x:u64) -> u64 = x\ninput n:i8\nlet z = f(n)",
            "fn f(x:u64) -> u64\nreturn x + secret\nendfn\ninput secret:u64\nlet y:u64 = f(2)",
            "struct S v:u64\nfn S.change(mut self)\nself.v = 1\nendfn\ninput s:S\ns.change()",
            "struct S v:u64\naccount a signer mut owned data:S[2]\nwith mut a.data[0] as x\nx.v = a.data[1].v\nendwith",
            "struct S v:u64\naccount a signer mut owned data:S[2]\nwith mut a.data[0] as x\nx.v = 0\nendwith\nx.v = 1",
            "struct S v:u64\nfn f(x:u64) -> S\nreturn S(x, x)\nendfn\nlet result:S = f(1)",
            "struct S v:u64\nfn f(x:u64) -> S\nreturn S(x)\nendfn\nif 1 == 1\nlet result:S = f(1)\nend\nlet y = result.v",
        ]:
            with self.subTest(src=src), self.assertRaises(ValueError):
                build(src)

    def test_native_sharing(self):
        c = build(
            "native fn scale(a:u64,b:u64) -> u64 = a*b\ninput n:u64\naccount state signer mut owned total:u64\nlet y = scale(n, n)\nstate.total = scale(y,n)"
        )
        calls = [
            pc + 1 + imm
            for pc, (op, _, r, _, imm, _) in enumerate(c.insns)
            if op == 0x85 and r == 1
        ]
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(set(calls)), 1)
        self.assertTrue(0 < calls[0] < len(c.insns))

    def test_block(self):
        build("fn f(x:u64) -> u64\nlet y:u64 = x + 1\nreturn y * 2\nendfn\nlet v:u64 = f(3)")

    def test_effect_contracts(self):
        prefix = "account src mut owned n:u64\naccount dst mut\naccount clock clockvar\n"
        for stmt in (
            "move_lamports(src,dst,clock.unix_timestamp)",
            "move_lamports(dst,src,src.n)",
            "move_lamports(src,src,src.n)",
            "close_pda(src,dst)",
            'pda src = [program_id("11111111111111111111111111111111"), dst.key]\nclose_pda(src,dst)',
        ):
            with self.subTest(stmt=stmt), self.assertRaises(ValueError):
                build(prefix + stmt)
        build(prefix + 'pda src = ["prefix", dst.key]\nclose_pda(src,dst)')

    def test_creation_order(self):
        prefix = (
            "account user signer mut\naccount state fresh mut amount:u64\n"
            'callee system "11111111111111111111111111111111"\naccount rent rentvar\n'
            'pda state = ["test",user.key]\n'
        )
        create = "create_pda(user,state,system,rent)\n"
        build(prefix + create + "state.amount = 42")
        for stmt in (
            "",
            "let y = state.amount\n" + create,
            create * 2,
            "invoke(system,[read(state)],[u8(0)])\n" + create,
            "if 1 == 1\n" + create + "end",
        ):
            with self.subTest(stmt=stmt), self.assertRaises(ValueError):
                build(prefix + stmt)
