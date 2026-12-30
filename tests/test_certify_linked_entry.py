"""Promises over the actual linked entry point, not a separately compiled handler."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from rb.dispatch import bundle
from rb.checks.promises import certify_linked

FIRST = """program allocate
checked integers
input selector:u8
account record mut owned value:u64
require record.value < 100 else 71
record.value = record.value + 1
accept
"""
SECOND = FIRST.replace("allocate", "release").replace("record.value < 100", "record.value > 0").replace("record.value + 1","record.value - 1")
RULE = """source case.root
input selector:u8
account record mut owned value:u64
allow selector == 3
allow record.value < 100
set record.value = record.value + 1
"""
OPTIONS = dict(decode_first=True, compact_scan=True, long_dispatch=True, typed_ranges=True,
               register_alloc=True, compact_predicates=True)

class LinkedEntry(unittest.TestCase):
    def verify(self, image, source, rule, selector, budget=8):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"case.root").write_text(source)
            path = root/"case.promise"
            path.write_text(rule)
            elf = root/"bundle.elf"
            elf.write_bytes(image)
            _, report = certify_linked(path, elf, selector=selector, back_edge_limit=budget)
            self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
            self.assertEqual(report["entry_pc"], 0)
            self.assertEqual(report["selected_input_byte"], selector)
            return report

    def test_both_routes_in_same_elf(self):
        image = bundle([(3,FIRST),(17,SECOND)], **OPTIONS)
        for source,rule,tag in ((FIRST,RULE,3),(SECOND,RULE.replace("== 3","== 17").replace("< 100","> 0").replace("+ 1","- 1"),17)):
            report = self.verify(image,source,rule,tag)
            self.assertEqual(report["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved"),report)
            print("Linked route",tag,report["elf_sha256"],report["claims"])

    def test_not_just_the_source(self):
        # Actual linked machine behavior differs from the independent rule.
        image = bundle([(3,FIRST.replace("+ 1","+ 2")),(17,SECOND)], **OPTIONS)
        report = self.verify(image,FIRST,RULE,3)
        self.assertEqual(report["claims"]["Effect"],"refuted")
        # A missing route cannot prove availability on a nonempty eligible domain.
        image = bundle([(17,SECOND)], **OPTIONS)
        report = self.verify(image,FIRST,RULE,3)
        self.assertEqual(report["claims"]["Works"],"refuted")
    
    def test_bad_selector(self):
        image = bundle([(3,FIRST),(17,SECOND)], **OPTIONS)
        with self.assertRaisesRegex(ValueError,"invalid linked selector"):
            self.verify(image,FIRST,RULE,256)

if __name__ == "__main__":
    unittest.main()
