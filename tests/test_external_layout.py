import unittest
from rb import ir
from rb.compiler import compile_program


class ExternalLayout(unittest.TestCase):
    def test_invalid(self):
        for decl in (
            "account a grow mut value:u64",
            "account a grow owned value:u64",
            "account a grow owned mut prefix value:u64",
            "account a prefix",
            "account a owned gap:opaque8\nstore64(a.gap,0,1)",
            "account a mut gap:opaque8\nstore64(a.gap,0,1)",
            "account a mut owned gap:opaque7\nstore64(a.gap,0,1)",
            "account a owned\nlet x:u64 = is_zero(a,0,257)",
            "account a owned\nlet x:u64 = is_zero(a,0,0)",
            "account a owned\nlet x:u64 = load128(a,0)",
            "account a prefix value:opaque0",
            "account a mut owned grow gap:opaque10241",
            "account a mut owned gap:opaque1 gap:u64",
            'account a prefix value:u64\npda a.value = ["hello"]',
            "account a mut owned gap:opaque1\nlet x:u8 = a.gap",
            "account a mut owned gap:opaque1\na.gap = 1",
        ):
            with self.subTest(decl=decl), self.assertRaises(ValueError):
                compile_program(
                    ir.encode("program sample\nchecked integers\n" + decl + "\naccept\n")
                )

    def test_field_is_not_authority(self):
        src = """program sample
checked integers
account a mut owned address:pubkey
callee target "11111111111111111111111111111111"
pda a.address = ["hello"]
invoke(target,[sign(a)],[u8(1)])
accept
"""
        with self.assertRaisesRegex(ValueError, "signer"):
            ir.encode(src)
