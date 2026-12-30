"""Fixed-extent prefix clearing checked against actual machine images."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from rb.dispatch import bundle
from rb.checks.promises import certify_linked
from rb.checks.promise_vm import execute
from rb.sbpf import MEMSET
from rb.branches import word

SOURCE="""program reset
checked integers
input tag:u8
account record signer mut owned prefix value:u64
require tag == 9 else 71
require data_len(record) == 40 else 72
require record.value > 0 else 73
record.value = 0
zero_tail(record)
accept
"""
RULE="""source reset.root
input tag:u8
account record signer mut owned prefix value:u64 tail=32
allow tag == 9
allow record.value > 0
set record.value = 0
clear_tail record
"""
OPTIONS=dict(decode_first=True,compact_scan=True,long_dispatch=True,typed_ranges=True,
             register_alloc=True,compact_predicates=True)

class PrefixTail(unittest.TestCase):
    def proof(self,source,rule=RULE):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"reset.root").write_text(SOURCE)
            contract=root/"reset.promise";contract.write_text(rule)
            image=root/"bundle.elf";image.write_bytes(bundle([(9,source)],**OPTIONS))
            return certify_linked(contract,image,selector=9)[1]

    def test_fixed_extent_and_wrong_clear(self):
        report=self.proof(SOURCE)
        self.assertEqual(report["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved"),report)
        self.assertEqual(report["prefix_tail_bytes"],{"record":32})
        report=self.proof(SOURCE.replace("zero_tail(record)\n",""))
        self.assertEqual(report["claims"]["Effect"],"refuted",report)
        report=self.proof(SOURCE,RULE.replace("clear_tail record","keep_tail record"))
        self.assertEqual(report["claims"]["Effect"],"refuted",report)

    def test_reject_missing_unaligned_and_outside_extent(self):
        for bad in (RULE.replace(" tail=32",""),RULE.replace("tail=32","tail=31")):
            with self.assertRaises(ValueError):self.proof(SOURCE,bad)
        # An arbitrary clear may not cross one byte of unmodeled memory.
        code=[(0xb7,2,0,0),(0xb7,3,0,16),(0x85,0,0,MEMSET),(0x95,0,0,0)]
        with self.assertRaisesRegex(ValueError,"clear outside"):
            list(execute(code,{(1,0,8):word(7)},{(1,0,8):"record.value"},
                         writable_fields={(1,0,8)},clear_regions=True))

if __name__=="__main__":unittest.main()
