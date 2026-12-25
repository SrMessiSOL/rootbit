import unittest
from pathlib import Path
from rb import dev, ir, lsp
from rb.compiler import Compiler
from rb.language import Program

SOURCE=Path('examples/v24/deposit.root').read_text()


def compile_source(text, compact=False):
    compiler=Compiler(Program(ir.encode(text)))
    compiler.compact_errors=compact
    return compiler,compiler.build()[0]


class NamedErrors(unittest.TestCase):
    def test_checked_store_target(self):
        src=Path('examples/v24/portfolio.root').read_text()
        for target in ('(book.last)', '(book).last', '((book.last))'):
            with self.assertRaisesRegex(ValueError, 'plain assignment target'):
                ir.encode(src.replace('book.last = side',target+' = 5'))

    def test_numeric_compatibility(self):
        numeric='\n'.join(line for line in SOURCE.splitlines() if not line.startswith('error '))
        numeric=numeric.replace('InvalidAmount','100').replace('CapacityExceeded','101')
        for compact in (False,True):
            c,binary=compile_source(SOURCE,compact)
            self.assertEqual(binary,compile_source(numeric,compact)[1])
            for amount,total,status in [(0,0,100),(1,999999,0),(2,999999,101),((1<<64)-1,0,101)]:
                dev.simulate(c,binary,dict(inputs=dict(amount=amount),accounts={'state':dict(total=total)},
                    status=status,expect={'state.total':total if status else total+amount}))

    def test_diagnostics(self):
        for replacement,reason in [('error InvalidAmount = 99','duplicate error'),
                ('error TooLarge = 100','already names'),('error Bad = 15','16..'),
                ('error Bad = 2147483648','16..'),('error Bad = -2','decimal_code')]:
            row=lsp.diagnostics(SOURCE.replace('error CapacityExceeded = 101',replacement))[0]
            self.assertEqual(row['range']['start']['line'],2)
            self.assertIn(reason,row['message'])
        with self.assertRaisesRegex(ValueError,'line 6: unknown error Typo'):
            compile_source(SOURCE.replace('else InvalidAmount','else Typo'))
        with self.assertRaisesRegex(ValueError,'before statements'):
            compile_source(SOURCE.replace('accept','error Late = 23\naccept'))

    def test_editor_and_loops(self):
        self.assertIn('InvalidAmount',lsp.completions(SOURCE,'require amount > 0 else '))
        loop=SOURCE.replace('require amount > 0 else InvalidAmount',
            'for i in 0..2\nrequire amount > i else InvalidAmount # else Ignore\ndone')
        compile_source(loop)
        compile_source(SOURCE.replace('error InvalidAmount = 100','error InvalidAmount = 2147483647'))

    def test_library(self):
        from rb.project import validate
        validate(b'error Limit = 23')
        with self.assertRaises(ValueError):
            validate(b'error = 23')
        with self.assertRaises(ValueError):
            validate(b'error Duplicate = 23\nerror Twice = 23')


class Language24(unittest.TestCase):
    def test_portfolio(self):
        import json
        from rb.client import interface
        src=Path('examples/v24/portfolio.root').read_text()
        meta={}
        c=Compiler(Program(ir.encode(src,meta)))
        binary=c.build()[0]
        abi=interface(c.p,meta)
        self.assertEqual(abi['enumFields'],{'side':'Side','book.last':'Side'})
        self.assertEqual(abi['arrays'],{'book.amounts':4})
        self.assertEqual(abi['errors'],{'TooLarge':200})
        case=json.loads(Path('examples/v24/portfolio.json').read_text())[0]
        trace=dev.simulate(c,binary,case,step=True,trace_limit=3)
        self.assertEqual(len(trace['steps']),3)
        for field,value,status in [('side',2,13),('index',4,13),('amount',501,200)]:
            dev.simulate(c,binary,dict(case,inputs={**case['inputs'],field:value},status=status,expect={}))
        case['accounts']['book']['last']=255
        dev.simulate(c,binary,dict(case,status=13,expect={}))

    def test_portfolio_error_precedence(self):
        src = Path('examples/v24/portfolio.root').read_text()
        for optimize in (False, True):
            for compact in (False, True):
                compiler = Compiler(Program(ir.encode(src)), optimize=optimize)
                compiler.compact_errors = compact
                binary = compiler.build()[0]
                builtin = 1 if compact else 13
                # Checked enum guards precede double(), which precedes indexing.
                for side, last, expected in [
                    (1, 0, 200), (2, 0, builtin), (1, 2, builtin),
                ]:
                    with self.subTest(optimize=optimize, compact=compact, side=side, last=last):
                        book = dict(amounts__0=3, amounts__1=7, amounts__2=11,
                                    amounts__3=19, last=last)
                        dev.simulate(compiler, binary, dict(
                            accounts={'book': book}, status=expected,
                            inputs=dict(index=4, side=side, amount=501)))

    def test_portfolio_exact_u64_boundary(self):
        src = Path('examples/v24/portfolio.root').read_text()
        maximum = (1 << 64) - 1
        for optimize in (False, True):
            compiler = Compiler(Program(ir.encode(src)), optimize=optimize)
            binary = compiler.build()[0]
            for index in range(4):
                for extra in (0, 1):
                    with self.subTest(optimize=optimize, index=index, extra=extra):
                        book = dict(amounts__0=3, amounts__1=7, amounts__2=11,
                                    amounts__3=19, last=0)
                        field = f'amounts__{index}'
                        book[field] = maximum - 1000 + extra
                        expected = {} if extra else {
                            'book.' + key: value
                            for key, value in {**book, field: maximum, 'last': 1}.items()
                        }
                        dev.simulate(compiler, binary, dict(
                            accounts={'book': book}, status=11 if extra else 0,
                            inputs=dict(index=index, side=1, amount=500),
                            expect=expected))

    def test_ranges(self):
        src="""program ranges
input x:u64
account data mut owned n:u8
var y:u8 = 0
y = x
data.n = y
accept
"""
        c,b=compile_source(src)
        for value in (0,255,256,(1<<64)-1):
            dev.simulate(c,b,dict(inputs={'x':value},accounts={'data':{'n':1}},
                status=0 if value<256 else 13,expect={'data.n':value if value<256 else 1}))

    def test_enum_assignment(self):
        src="""program test
checked enum Side Buy Sell
checked enum State On Off
account data mut owned kind:Side
data.kind = State.On
accept
"""
        for rhs in ('State.On','2'):
            with self.assertRaises(ValueError):
                compile_source(src.replace('State.On',rhs))
        compile_source(src.replace('State.On','Side.Sell'))

    def test_modules(self):
        import tempfile
        from rb import project
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)/'app'
            project.create(base)
            for name,add in [('inc',1),('bump',2)]:
                lib=base/(name+'.root')
                lib.write_text(f'fn add(x)\nlet y = x + {add}\nreturn y\nend\n')
                project.change(base,source=lib)
            path=base/'src/main.root'
            text="""program sample
use inc as first
use bump as second
account data mut owned value:u64
let y = first::add(data.value)
data.value = second::add(y)
accept
"""
            path.write_text(text)
            c,b=compile_source(project.source(path))
            dev.simulate(c,b,dict(inputs={},accounts={'data':{'value':9}},status=0,expect={'data.value':12}))
            path.write_text(text.replace('second::add','second::typo'))
            with self.assertRaisesRegex(ValueError,'unknown module member'):
                project.source(path)

    def test_functions_reject_captures(self):
        for invalid in ('return unrelated','let a = 1','return foo(x)','return x\nreturn x'):
            with self.assertRaises(ValueError):
                compile_source('program test\nfn foo(x)\n'+invalid+'\nend\naccept')
