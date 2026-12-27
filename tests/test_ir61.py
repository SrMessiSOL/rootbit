import hashlib
import json
from pathlib import Path
import unittest

from rb import codec, ir, project
from rb.compiler import compile_program

ROOT = Path(__file__).resolve().parents[1]


class HistoricalIR(unittest.TestCase):
    def test_public_vectors(self):
        projects = json.loads((ROOT/'reports/c01/migration.json').read_bytes())['projects']
        vectors = json.loads((ROOT/'reports/c02/ir61.json').read_bytes())
        self.assertEqual(set(vectors), set(projects))
        for name, data in vectors.items():
            with self.subTest(name=name):
                blob = bytes.fromhex(data)
                public = projects[name]['artifacts']['3.7.3']
                self.assertEqual(hashlib.sha256(blob).hexdigest(), public['rbb'])
                self.assertTrue(blob.startswith(b'RB\x06\x01'))
                elf, _ = compile_program(blob)
                self.assertEqual(hashlib.sha256(elf).hexdigest(), public['so'])
                if name != 'fresh':
                    src = project.source(ROOT/'dx/starters'/name/'src/main.root')
                    self.assertEqual(ir.encode(src), blob)

    def test_format_errors(self):
        for data, reason in [
            (b'RB\x06\x02\0\0',r'unsupported IR version 6\.2'),
            (ir.MAGIC+b'\x01\0','truncated IR'),
            (ir.MAGIC+bytes(2)+bytes(10),'invalid statement record'),
            (ir.MAGIC+bytes(2)+bytes.fromhex('000100000001000000000000'),'invalid symbol')
        ]:
            with self.subTest(data=data), self.assertRaisesRegex(ValueError,'^'+reason+'$'):
                ir.decode(data)
        with self.assertRaises(ValueError):
            codec.decode(b'RB\x06\x02\0\0')
