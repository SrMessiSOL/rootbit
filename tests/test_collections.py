"""General collection rules. No program-name dispatch."""

from pathlib import Path
import unittest
from rb import ir
from rb.compiler import Compiler
from rb.dev import simulate
from rb.language import Program

BASE = """program demo
input n:u64
account a mut owned sizeNow:u64 xs:u64[sizeNow<=4] result:u64
"""


def make(body, header=BASE):
    c = Compiler(Program(ir.encode(header + body + "\naccept\n")))
    return c, c.build()[0]


class Collections(unittest.TestCase):
    def run_case(self, body, n=1, size=3, err=0, expected=0):
        c, b = make(body)
        fields = dict(sizeNow=size, result=0, xs__0=2, xs__1=4, xs__2=8, xs__3=16)
        simulate(
            c,
            b,
            dict(
                inputs=dict(n=n), accounts=dict(a=fields), status=err, expect={"a.result": expected}
            ),
        )

    def test_zero_and_cap(self):
        body = "for i in 0..n limit 4\na.result = a.result + 1\ndone"
        self.run_case(body, 0)
        self.run_case(body, 4, expected=4)
        self.run_case(body, 5, err=13)
        self.run_case(body, 2**64 - 1, err=13)

    def test_snapshot(self):
        self.run_case(
            "var k = n\nfor i in 0..k limit 4\nk = 0\na.result = a.result + 1\ndone", 3, expected=3
        )

    def test_shrink(self):
        self.run_case("slice v = a.xs[0..3]\ntruncate(a.xs,1)\na.result = v[0]", err=13)

    def test_alias(self):
        self.run_case(
            "slice v = a.xs[1..3]\nslice u = a.xs[0..2]\nv[0] = 90\na.result = u[1]", expected=90
        )

    def test_active_bound(self):
        self.run_case("a.result = a.xs[3]", err=13)
        self.run_case("a.result = a.xs[n]", 2, expected=8)
        self.run_case("a.result = 1", size=5, err=13)

    def test_short_and_long_have_same_code_size(self):
        body = "for i in 0..len(a.xs)\na.result = a.result + a.xs[i]\ndone"
        sizes = [len(make(body, BASE.replace("<=4", f"<={n}"))[1]) for n in (4, 65, 128, 256)]
        self.assertEqual(len(set(sizes)), 1)

    def test_reject(self):
        for b in [
            "for i in 0..n\na.result = i\ndone",
            "a.sizeNow = 4",
            "a.result = a.xs__3",
            "a.xs__1 = n",
            "slice v = a.xs[0..2]\npush(v,4)",
            "slice v = a.xs[0..1]\ntruncate(v,0)",
            "if n > 0\nslice v = a.xs[0..1]\nend\na.result = v[0]",
        ]:
            with self.subTest(body=b), self.assertRaises(ValueError):
                make(b)

    def test_layout(self):
        for h in [
            BASE.replace("<=4", "<=1025"),
            BASE.replace("sizeNow:u64", "sizeNow:u8"),
            BASE.replace("<=4", "<=0"),
            BASE.replace("xs:u64", "xs:pubkey"),
        ]:
            with self.subTest(header=h), self.assertRaises(ValueError):
                make("a.result = 0", h)

    def test_account_permissions(self):
        for h in [BASE.replace("mut ", ""), BASE.replace("owned ", "")]:
            with self.assertRaises(ValueError):
                make("a.xs[0] = 1", h)
        with self.assertRaises(ValueError):
            make("xs[0] = 1", "program p\ninput n:u64 xs:u64[n<=4]\naccount a mut owned y:u64\n")

    def test_raw_ir(self):
        with self.assertRaises(ValueError):
            make("a.result = __rb24_at(a.xs__0, 4, 0)")
        meta = {}
        b = ir.encode(BASE + "a.result = a.xs[n]\naccept", meta)
        self.assertEqual(meta["arrayLengths"], {"a.xs": "a.sizeNow"})
        self.assertEqual(Compiler(Program(b)).build()[0], make("a.result = a.xs[n]")[1])

    def test_documented_programs(self):
        for name in ["portfolio", "queue", "credits", "meter"]:
            text = (Path(__file__).resolve().parents[1] / "scale" / (name + ".root")).read_text()
            c = Compiler(Program(ir.encode(text)))
            with self.assertRaisesRegex(ValueError, "verification"):
                c.build(verify_all=True)

    def test_nested_dynamic_iterations(self):
        self.run_case(
            "for i in 0..n limit 3\nfor j in 0..len(a.xs)\na.result = a.result + a.xs[j]\ndone\ndone",
            n=2,
            expected=28,
        )
        self.run_case(
            "for i in 0..n limit 3\nfor j in 0..len(a.xs)\na.result = a.result + a.xs[j]\ndone\ndone",
            n=0,
        )

    def test_after_slice_capture(self):
        self.run_case("var x = n\nslice r = a.xs[x..3]\nx = 2\na.result = r[0]", expected=4)

    def test_large_fixed(self):
        c, b = make("a.result = a.xs[n]", BASE.replace("sizeNow<=4", "100"))
        fields = {f"xs__{i}": i * 2 for i in range(100)}
        fields.update(sizeNow=0, result=0)
        simulate(c, b, dict(inputs={"n": 99}, accounts=dict(a=fields), expect={"a.result": 198}))
        simulate(
            c,
            b,
            dict(inputs={"n": 100}, accounts=dict(a=fields), status=13, expect={"a.result": 0}),
        )
