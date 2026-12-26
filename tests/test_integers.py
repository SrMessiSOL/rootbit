import unittest
from rb import ir
from rb.compiler import Compiler
from rb.language import Program


class Integers(unittest.TestCase):
    def compile(self, expression, verify=False):
        code = f"""program test
checked integers
input a:i8 b:u64
account data signer mut owned value:i8
data.value = {expression}
accept
"""
        return Compiler(Program(ir.encode(code))).build(verify_all=verify)

    def test_checked(self):
        self.compile("a + i8(b)")
        for expr in ["a + b", "128", "-129", "a / b", "a ** 3"]:
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                self.compile(expr)

    def test_no_proof_claim(self):
        with self.assertRaisesRegex(ValueError, "verification"):
            self.compile("a", True)

    def test_legacy_comment(self):
        from rb.numeric import lower

        src = "program test\n# input a:i64\naccept\n"
        self.assertEqual(lower(src), (src, None))
        legacy = "program test\ninput a:u32\naccept\n"
        self.assertEqual(lower(legacy), (legacy, None))
