"""Guard the optional PDA address calculation on pre-existing independent inputs."""
from importlib.util import find_spec
from unittest.mock import patch
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle


class FrameAddresses(unittest.TestCase):
    def test_register_image(self):
        from tests import test_inline_bump as register

        image = bundle([(1, register.SOURCE)], inline_bump=True, decode_first=True,
                       errors={"pda.receipt": 777, "seeds.receipt": "InvalidSeeds"})
        self.assertLessEqual(len(image), 1336)

    @unittest.skipUnless(find_spec("solders"), "signed VM required")
    def test_two_spl_treasury_directions(self):
        from tests import test_cpi_roles as roles

        image, _ = compile_program(ir.encode(roles.SOURCE), inline_bump=True)
        self.assertLessEqual(len(image), 5536)
        fixture = roles.Treasury()
        fixture.setUp()
        fixture.vm.add_program(fixture.program, image)
        for tag, amount, limit, reserve in ((1, 3, 1925, 17), (0, 2, 1874, 22)):
            with self.subTest(tag=tag):
                fixture.install()
                self.assertLessEqual(fixture.send(tag, amount), limit)
                for key, value in ((fixture.reserve, reserve), (fixture.wallet, 100-reserve)):
                    data = fixture.vm.get_account(key).data
                    self.assertEqual(int.from_bytes(data[64:72], "little"), value)

    @unittest.skipUnless(find_spec("solders"), "signed VM required")
    def test_creation_costs_on_matching_receipts(self):
        from scale.foundation import pda

        for variant, limit in (("native", 2496), ("pinocchio", 3096)):
            with patch.dict(pda.OPTIONS, inline_bump=True, compact_scan=True, packed_loads=True):
                image = pda.compile_visits(variant)
            self.assertLessEqual(len(image), limit)
            reference = pda.compile_visits(variant)
            cases = [*pda.cases(variant), *(dict(name=f, fault=f) for f in pda.FAULT_ERRORS)]
            for case in cases:
                with self.subTest(variant=variant, case=case["name"]):
                    expected, _ = pda.execute(reference, variant, **case)
                    receipt, cu = pda.execute(image, variant, **case)
                    self.assertEqual(receipt, expected)
                    if case["name"] == "create 0":
                        self.assertLessEqual(cu, 1800)
