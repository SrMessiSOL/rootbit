import unittest
from rb.compiler import Compiler
from rb.language import Program
from rb import ir


class Composition(unittest.TestCase):
    def build(self, text, verify=False):
        return Compiler(
            Program(ir.encode("program demo\nchecked integers\n" + text + "\naccept\n"))
        ).build(verify_all=verify)[0]

    def test_reject(self):
        for text in [
            "input values:i8[2]\nvalues[0] = 2",
            "input values:i8[2] pos:i16\nlet x = values[pos]",
            "input x:i128[513]",
            "input x:i8[0]",
            "input x:i16[n<=2] n:u64",
            "account a signer mut owned n:u64 x:i16[n<=2]\na.n = 2",
            "account a signer mut owned n:u64 x:i8[n<=2] y:i8[n<=2]",
            "input a:u16[2]\nslice w = a[0..1]\nw[0] = 0",
            "input a:u16[2]\nif 1 == 1\nslice w = a[0..1]\nend\nlet x = w[0]",
            "struct Bad value:Bad",
            "struct A x:i8 x:u8",
            "fn f(x:u8) -> u8 = f(x)\nlet y = f(1)",
            "fn f(x:u8) -> u8 = secret\ninput secret:u8\nlet y = f(1)",
            "fn f(x:u8) -> i16 = x\nlet y = f(1)",
            "fn f(x:u8) -> u8 = x\nlet y = f()",
            "struct T x:i16\ninput a:T\nlet y = a.missing()",
            "input a:u16[2]\nlet y:i16 = a[0]",
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.build(text)

    def test_no_proof(self):
        with self.assertRaisesRegex(ValueError, "verification"):
            self.build("input a:i16[2]\nlet x = a[0]", True)

    def test_shadow(self):
        self.build("fn plus(x:i64) -> i64 = x + 1\ninput x:u8 y:i64\nlet z = plus(plus(y))")

    def test_nested(self):
        self.build(
            "struct A n:i8\nstruct B inner:A\nfn B.get_value(self) -> i8 = self.inner.n\ninput b:B\nlet n = b.get_value()"
        )
