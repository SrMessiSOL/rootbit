"""Fixed opaque fields must decode to independent, exact-length byte copies.

Honor the input view's offset, reject short and long buffers, and keep the
physical offsets of adjacent scalar fields. Prefix layouts stay variable.
"""
import shutil
import subprocess
import unittest

from rb import client, ir
from rb.compiler import Compiler
from rb.language import Program


STAMP = """program stamp
checked integers
account state mut owned slot:opaque8
store64(state.slot,0,1)
accept
"""

METER = """program sensor
checked integers
account meter owned code:u8 signature:opaque3 value:u64 tail:opaque2
require meter.code == 3
accept
"""


def typescript(source):
    metadata = {}
    compiler = Compiler(Program(ir.encode(source, metadata)))
    compiler.build()
    return client.typed(client.interface(compiler.p, metadata))


class OpaqueClients(unittest.TestCase):
    def test_fixed_offsets(self):
        self.assertIn("data.subarray(0,8)", typescript(STAMP))
        mixed = typescript(METER)
        self.assertIn("data.subarray(1,4)", mixed)
        self.assertIn("v.getBigUint64(4,true)", mixed)
        self.assertIn("data.subarray(12,14)", mixed)
        self.assertIn("data.subarray(0,65536)", typescript(STAMP.replace("opaque8", "opaque65536")))
        self.assertNotIn("function decode_meter", typescript(METER.replace("owned", "owned prefix")))

    def test_invalid_extent_is_never_clipped(self):
        abi = client.interface(Program(ir.encode(STAMP)))
        field = abi["accounts"][0]["fields"][0]
        for offset, kind in [(-1, "opaque8"), (1, "opaque8"), (0, "opaque0")]:
            field.update(offset=offset, type=kind)
            with self.assertRaisesRegex(ValueError, "outside fixed layout"):
                client.typed(abi)

    @unittest.skipUnless(shutil.which("node"), "requires Node with TypeScript support")
    def test_generated_reader(self):
        version = subprocess.check_output(["node", "--version"], text=True).strip()
        major, minor = map(int, version.lstrip("v").split(".")[:2])
        if major < 22 or (major == 22 and minor < 18) or (major == 23 and minor < 6):
            self.skipTest("requires Node 22.18 or newer")
        checks = """
import assert from 'node:assert/strict';
const input = Buffer.from([99,3,4,5,6,7,0,0,0,0,0,0,0,8,9,88]).subarray(1,15);
const event = decode_meter(input);
assert.equal(event.code,3);
assert.equal(event.value,7n);
assert.deepEqual([...event.signature],[4,5,6]);
assert.deepEqual([...event.tail],[8,9]);
event.signature.fill(42);
assert.equal(input[1],4);
input[12]=0;
assert.equal(event.tail[0],8);
for(const n of [0,13,15]) assert.throws(()=>decode_meter(new Uint8Array(n)), RangeError);
"""
        subprocess.run(["node", "--input-type=module-typescript"], input=typescript(METER)+checks,
                       check=True, text=True, timeout=20)
