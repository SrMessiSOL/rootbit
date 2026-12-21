"""Regressions for multiline function calls nested inside expressions (#7)."""
import unittest
from rb import dev, ir
from rb.compiler import Compiler
from rb.language import Program

HEAD='''program nested
type Bps = u64 0..10000
input x:Bps y:Bps
account s mut owned out:u64
fn add_bps(a, b)
    let sum = a + b
    return sum
end
fn half<T>(a: T) -> T
    let r = a / 2
    return r
end
'''


def build(body):
    compiler=Compiler(Program(ir.encode(HEAD+body+'\naccept')))
    return compiler,compiler.build()[0]


def run(compiled,x,y,status,out):
    dev.simulate(*compiled,dict(inputs=dict(x=x,y=y),accounts={'s':dict(out=0)},
        status=status,expect={'s.out':out}))


class NestedFunctionCalls(unittest.TestCase):
    def test_range_conversion_matches_bound_local(self):
        nested=build('let res:Bps = Bps(add_bps(x, y))\ns.out = res')
        self.assertEqual(nested[1],build('let t = add_bps(x, y)\nlet res:Bps = Bps(t)\ns.out = res')[1])
        run(nested,3,4,0,7)
        run(nested,0,10000,0,10000)
        run(nested,6000,5000,13,0)

    def test_outer_call_with_nested_arguments(self):
        for body in ['let r = add_bps(add_bps(x, 1), y)\ns.out = r',
                     'let r = add_bps(x, add_bps(y, 1))\ns.out = r',
                     's.out = add_bps(add_bps(x, 1), y)']:
            with self.subTest(body=body):
                run(build(body),3,4,0,8)

    def test_require(self):
        run(build('require add_bps(x, y) > 7\ns.out = 1'),3,5,0,1)
        run(build('require add_bps(x, y) > 7 else 77\ns.out = 1'),3,4,77,0)

    def test_condition(self):
        prog=build('if add_bps(x, y) > 7\ns.out = x\nelse\ns.out = add_bps(add_bps(x, y), 1)\nend')
        run(prog,3,5,0,3)
        run(prog,3,4,0,8)

    def test_nested_generic_call(self):
        run(build('let r:Bps = Bps(half<u64>(x))\ns.out = r'),9,0,0,4)
        u8=build('s.out = add_bps(half<u8>(x), y)')
        run(u8,10,4,0,9)
        run(u8,256,4,13,0)

    def test_nested_call_diagnostics(self):
        for body,reason in [('s.out = Bps(add_bps(x))','wrong function arguments for add_bps'),
                            ('s.out = add_bps(half(x), y)','generic function expects'),
                            ('s.out = add_bps(add_bps<u8>(x, 1), y)','unexpected type argument')]:
            with self.subTest(body=body), self.assertRaisesRegex(ValueError,reason):
                build(body)


if __name__=='__main__':
    unittest.main()
