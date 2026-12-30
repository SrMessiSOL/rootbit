"""Independent fixed-metadata and whole 256-bit key promises."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from rb.dispatch import bundle
from rb.checks.promises import certify_linked

ASSIGN = """program delegate
checked integers
input tag:u8
account registry mut owned controller:pubkey delegate_key:pubkey
account operator signer
account replacement
require registry.controller == operator.key else 71
registry.delegate_key = replacement.key
accept
"""
RULE = """source case.root
input tag:u8
account registry mut owned controller:pubkey delegate_key:pubkey
account operator signer size=0
account replacement size=0
allow tag == 7
allow registry.controller == operator.key
set registry.delegate_key = replacement.key
keep registry.controller
"""
RENAME = """program rename
checked integers
input tag:u8 chosen:pubkey
account record signer mut owned current:pubkey
record.current = chosen
accept
"""
RENAME_RULE = """source case.root
input tag:u8 chosen:pubkey
account record signer mut owned current:pubkey
allow tag == 9
set record.current = chosen
"""
OPTIONS=dict(decode_first=True,compact_scan=True,long_dispatch=True,typed_ranges=True,register_alloc=True)

class FixedKeys(unittest.TestCase):
    def proof(self, image, source, rule, tag):
        with TemporaryDirectory() as d:
            p=Path(d)
            (p/"case.root").write_text(source)
            f=p/"case.promise";f.write_text(rule)
            elf=p/"full.elf";elf.write_bytes(image)
            return certify_linked(f,elf,selector=tag)[1]
    def test_two_key_routes_and_distinct_size_scopes(self):
        image=bundle([(7,ASSIGN),(9,RENAME)],**OPTIONS)
        for first,second in ((0,0),(3,19),(128,1)):
            rule=RULE.replace("operator signer size=0",f"operator signer size={first}").replace("replacement size=0",f"replacement size={second}")
            report=self.proof(image,ASSIGN,rule,7)
            self.assertEqual(report["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved"),report)
            self.assertEqual(report["metadata_account_sizes"],{"operator":first,"replacement":second})
            print("Key route",report["elf_sha256"],report["metadata_account_sizes"],report["claims"])
        report=self.proof(image,RENAME,RENAME_RULE,9)
        self.assertEqual(report["claims"],dict(OnlyIf="proved",Works="proved",Effect="proved"),report)
    def test_wrong_key_and_bad_layout(self):
        image=bundle([(7,ASSIGN.replace("= replacement.key","= operator.key")),(9,RENAME)],**OPTIONS)
        self.assertEqual(self.proof(image,ASSIGN,RULE,7)["claims"]["Effect"],"refuted")
        with self.assertRaisesRegex(ValueError,"metadata-only account must be read-only"):
            self.proof(image,ASSIGN,RULE.replace("replacement size=0","replacement mut owned size=0"),7)

if __name__=="__main__": unittest.main()
