"""Independent source, solver and linked machine checks for signer-bound closure."""
from importlib.util import find_spec
import unittest

from rb.dispatch import bundle
from tools.check_bundle import check_bundle
from tools.check_fixed_close import prove
from test_lean_close import RECEIPT, PLAIN, PUBLIC


@unittest.skipUnless(find_spec("z3"), "requires Z3")
class CloseEffects(unittest.TestCase):
    def test_distinguish_declared_refund_policies(self):
        for source, public, signer in ((RECEIPT, False, True), (PUBLIC, True, False),
                                      (PUBLIC.replace("renter mut", "renter mut signer"), True, True)):
            routes = [(7, source)]
            site = check_bundle(routes, bundle(routes))["handlers"][0]["fixed_close"]
            self.assertEqual((site["public_refund"], site["recipient_signer"]), (public, signer))

    def test_register_stack_and_packed_array(self):
        for size, other, suffix in ((41, 0, ""), (255, 3, "memo:opaque214"),
                                    (256, 4, "memo:opaque215"), (4096, 5, "memo:opaque4055"),
                                    (137, 0, "items:pubkey[3]"), (65, 4, "items:u64[3]")):
            source = RECEIPT.replace("refund:pubkey", suffix + " refund:pubkey").replace(
                "account receipt", "".join(f"account a{i}\n" for i in range(other)) + "account receipt")
            routes = [(5, PLAIN), (7, source)]
            flags = dict(decode_first=True, typed_ranges=True, register_alloc=True)
            report = check_bundle(routes, bundle(routes, **flags), **flags)
            self.assertIn("fixed close effects", report["scope"])
            second, = [h["fixed_close"] for h in report["handlers"] if h["selectors"] == [7]]
            self.assertEqual(second["authority_offset"], 88+size-32)
            self.assertEqual(second["zero_range"], [40, 88+size])
            self.assertEqual(second["credit_range"], [72, 80])
            self.assertEqual(second["memset_pc"] is not None, size >= 256)

    def test_exact_seven_byte_suffix_is_bound_to_the_linked_store_widths(self):
        routes = [(7, RECEIPT.replace("refund:pubkey", "memo:opaque6 refund:pubkey"))]
        image = bundle(routes)
        site = check_bundle(routes, image)["handlers"][0]["fixed_close"]
        self.assertEqual(site["zero_range"], [40, 88+47])
        pcs = site["stores"][-9:-6]
        self.assertEqual([image[120+8*i] for i in pcs], [0x63, 0x6b, 0x73])
        for pc in pcs:
            wrong = bytearray(image)
            wrong[120+8*pc] = 0x7b
            with self.assertRaisesRegex(ValueError, "fixed close|clear extent"):
                check_bundle(routes, bytes(wrong))

    def test_solver_does_not_accept_incomplete_or_shifted_frames(self):
        clear = ((40, 48), (88, 64))
        prove(64, 88, 72, clear)
        for args in ((64, 88, 80, clear), (64, 121, 72, clear),
                     (64, 88, 72, ((40, 48), (88, 63))),
                     (64, 88, 72, ((40, 48), (87, 64)))):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "unproved fixed close"):
                prove(*args)

    def test_actual_instructions_before_link_recipe_equality(self):
        for program in (RECEIPT, RECEIPT.replace("refund:pubkey", "refund:pubkey tail:opaque240")):
            routes = [(7, program)]
            image = bundle(routes)
            site = check_bundle(routes, image)["handlers"][0]["fixed_close"]
            modifications = [(site["start"]+i*3, 2) for i in range(4)]
            modifications += [(site["credit_pc"]-1, 0), (site["credit_pc"], 2),
                              (site["stores"][-1], 2), (site["end"], 0)]
            if site["memset_pc"] is not None:
                modifications.extend([(site["memset_pc"]-1, 4), (site["memset_pc"], 4)])
            else:
                modifications.append((site["stores"][1], 2))
            for pc, offset in modifications:
                alternate = bytearray(image)
                alternate[120+8*pc+offset] ^= 1
                with self.subTest(pc=pc), self.assertRaisesRegex(
                        ValueError, "fixed close|unexpected instruction|unsupported control flow"):
                    check_bundle(routes, bytes(alternate))
