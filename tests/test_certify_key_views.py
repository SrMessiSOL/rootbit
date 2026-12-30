"""Verify explicit read-only views of preserved packed key bytes."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from rb.dispatch import bundle
from rb.checks.promises import certify_linked
SOURCE="""program evaluate
checked integers
input tag:u8 chosen:pubkey
account state mut owned key_bytes:opaque32 flag:u64
if is_zero(state, 0, 32) == 1
    state.flag = 1
else
    state.flag = 0
end
accept
"""
RULE="""source case.root
input tag:u8 chosen:pubkey
account state mut owned key_bytes:pubkey flag:u64
allow tag == 3
set state.flag = 1 if state.key_bytes == 0 else 0
keep state.key_bytes
"""
OTHER=SOURCE.replace("evaluate","evaluate_inverse").replace("state.flag = 1","state.flag = 2")
OPTIONS=dict(decode_first=True,compact_scan=True,long_dispatch=True,typed_ranges=True,register_alloc=True)
class ReadViews(unittest.TestCase):
    def proof(self,image,source,rule,selector):
        with TemporaryDirectory() as d:
            p=Path(d)
            (p/"case.root").write_text(source)
            contract=p/"case.promise";contract.write_text(rule)
            elf=p/"case.elf";elf.write_bytes(image)
            return certify_linked(contract,elf,selector=selector)[1]
    def test_preserved_key_view(self):
        image=bundle([(3,SOURCE),(5,OTHER)],**OPTIONS)
        for tag,source,rule in ((3,SOURCE,RULE),(5,OTHER,RULE.replace("tag == 3","tag == 5").replace("= 1 if","= 2 if"))):
            report=self.proof(image,source,rule,tag)
            self.assertEqual(report["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved"),report)
            self.assertEqual(report["read_only_key_views"],["state.key_bytes"])
    def test_write_to_view_fails_closed(self):
        changed=SOURCE.replace("key_bytes:opaque32","key_bytes:pubkey").replace("accept","state.key_bytes = chosen\naccept")
        image=bundle([(3,changed)],**OPTIONS)
        with self.assertRaisesRegex(ValueError,"write to read-only field"):
            self.proof(image,SOURCE,RULE,3)
    def test_wrong_condition_refuted(self):
        image=bundle([(3,SOURCE)],**OPTIONS)
        self.assertEqual(self.proof(image,SOURCE,RULE.replace("== 0","!= 0"),3)["claims"]["Effect"],"refuted")
if __name__=="__main__":unittest.main()
