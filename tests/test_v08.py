import csv, json, subprocess, sys, unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from rb.ir import encode
from rb.compiler import compile_program
from rb.frontend import lower
from rb import project

ROOT=Path(__file__).resolve().parents[1]

class Preview(unittest.TestCase):
    def test_examples(self):
        for p in (ROOT/'examples/v08').glob('*.root'):
            self.assertEqual(compile_program(encode(p.read_text()))[0],p.with_suffix('.so').read_bytes())
    def test_native_limit(self):
        # The previous unroll limit remains a lowering boundary.
        for count in (65, 65535):
            src = f"for j in 0..{count}\nrequire 1 == 1\ndone"
            self.assertIn(f"for j in 0..{count}", lower(src))

    def test_limits(self):
        for src in ['for j in 0..65536\naccept\ndone','for j in 0..3\naccept',
                    'struct Box a:u64[3]\naccount s :Box\nlet x = s.a[3]',
                    'enum E A A','enum E A B\nlet x = E.C',
                    'account s mut owned kind:u8\ninit(s, 1)']:
            with self.assertRaises(ValueError):lower(src)
    def test_authorization(self):
        for example,old,new in [('close','signer ',''),('init','signer ',''),('create','11111111111111111111111111111111','11111111111111111111111111111112'),('spl','source mut token','source mut token2022'),('spl','authority signer','authority')]:
            text=(ROOT/'examples/v08'/(example+'.root')).read_text()
            with self.assertRaises(ValueError):compile_program(encode(text.replace(old,new)))
    def test_branch_facts(self):
        src='''program demo
input x:u64
account s mut owned value:u64
if x < 100
require x <= 10
s.value = x * 2
else
s.value = x * 2
end
accept'''
        _,asm=compile_program(encode(src))
        self.assertEqual(asm.count('goto error_11'),1)
    def test_project(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp)/'sample'
            project.create(base)
            f=base/'library.root'
            f.write_text('fn twice(x) = x + x\n')
            project.change(base,source=f)
            main=base/'src/main.root'
            main.write_text('program test\nuse library\nlet v = twice(10)\naccept')
            for mode in ('check','build'):
                subprocess.run([sys.executable,str(ROOT/'rootbit.py'),mode],cwd=base,check=True,capture_output=True)
            self.assertTrue((base/'build/main.so').is_file())
            next((base/'vendor').glob('*.root')).write_text('fn twice(x) = 0')
            with self.assertRaises(ValueError):project.source(main)
            project.change(base,remove='library')
            with self.assertRaises(ValueError):project.source(main)
            f.write_text('invoke(bad, [], [])')
            with self.assertRaises(ValueError):project.change(base,source=f)
    def test_defi(self):
        for p in (ROOT/'defi/src').glob('*/program.root'):
            self.assertEqual(compile_program(encode(p.read_text()))[0],(ROOT/'defi/bin/rootbit'/(p.parent.name+'.so')).read_bytes())
        with (ROOT/'defi/results.csv').open() as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len({(r['group'],r['action'],r['impl'],r['scale']) for r in rows}),405)
