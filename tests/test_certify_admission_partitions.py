"""An admitted slice cannot hide forbidden success or missing availability."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from rb.dispatch import bundle
from rb.checks.promises import certify,certify_linked
from test_certify_linked_entry import FIRST,SECOND,RULE,OPTIONS


class AdmissionPartitions(unittest.TestCase):
    def run_case(self,source=FIRST,rule=RULE,linked=True,include=True):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"case.root").write_text(FIRST if linked else source)
            contract=root/"case.promise";contract.write_text(rule)
            if linked:
                elf=root/"full.elf"
                elf.write_bytes(bundle(([(3,source)] if include else [])+[(17,SECOND)],**OPTIONS))
                report=certify_linked(contract,elf,selector=3,partition_admission=True)[1]
            else:
                report=certify(contract,partition_admission=True)[1]
            self.assertEqual(report["input_partitions"]["coverage"],"proved")
            self.assertGreater(report["input_partitions"]["count"],1)
            return report

    def test_complete_domain_linked_and_standalone(self):
        self.assertEqual(self.run_case()["status"],"proved")
        standalone=FIRST.replace("require record.value","require selector == 3 else 70\nrequire record.value")
        self.assertEqual(self.run_case(standalone,linked=False)["status"],"proved")

    def test_refutes_bad_effect_missing_route_and_forbidden_success(self):
        wrong=self.run_case(FIRST.replace("+ 1","+ 2"))
        self.assertEqual(wrong["claims"]["Effect"],"refuted")
        self.assertEqual(self.run_case(include=False)["claims"]["Works"],"refuted")
        over=self.run_case(rule=RULE.replace("< 100","< 99"))
        self.assertEqual(over["claims"]["OnlyIf"],"refuted")
        self.assertEqual(over["counterexamples"]["OnlyIf"]["initial"]["record.value"],99)
