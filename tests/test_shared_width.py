"""A common fixed data length is a sufficient guard for the selector load."""
import unittest
from rb.build_profile import DISPATCH, SCAN_DISPATCH
from rb.bundle_cli import build
from rb.dispatch import bundle
from tests import test_dispatch_envelope as shop


FIXED = [(11, shop.FINISH), (13, shop.ACK)]


class CommonWidth(unittest.TestCase):
    def test_profile_and_exclusions(self):
        self.assertEqual(dict(DISPATCH), dict(SCAN_DISPATCH, shared_width=True))
        for opts in (dict(shared_width=1), dict(shared_width=True),
                     dict(shared_width=True, decode_first=True)):
            with self.assertRaisesRegex(ValueError, "shared width"):
                bundle(FIXED, **opts)
        for routes, opts in ((shop.ROUTES, {}), (FIXED, dict(wire_variants=True)),
                             (FIXED, dict(allow_trailing_input=True)),
                             (FIXED, dict(trailing_inputs={shop.ACK}))):
            self.assertEqual(bundle(routes, **SCAN_DISPATCH, **opts), bundle(routes, **DISPATCH, **opts))

    def test_inline_contract(self):
        single = dict(tag=11, source=shop.FINISH)
        for rows in ([], [single, single], [dict(single, tag=True)], [dict(single, tag=256)],
                     [{"tag": 11, "path": "test.root"}], [dict(single, path="test.root")]):
            with self.assertRaises(ValueError):
                build(rows, "experimental")

    @unittest.skipIf(shop.LiteSVM is None, "signed LiteSVM required")
    def test_exact_abi_and_precedence(self):
        call = shop.OnChainEnvelope().check_call
        for long in (False, True):
            images = []
            bodies = []
            for options in (SCAN_DISPATCH, DISPATCH):
                layout = []
                image = bundle(FIXED, **options, errors=shop.ERR, _layout=layout, long_dispatch=long)
                images.append(image)
                bodies.append(image[120 + 8 * layout[0][2]:])
            self.assertEqual(len(images[0]) - len(images[1]), 16)
            self.assertEqual(*bodies)
            for data, roles, error, saved in (
                (b"", "", "InvalidInstructionData", 0),
                (b"\xff" + shop.JOB[1:], "TS", "InvalidInstructionData", 0),
                (shop.JOB[:-1], "", "InvalidInstructionData", None),
                (shop.RECEIPT + b"x", "TS", "InvalidInstructionData", None),
                (shop.JOB, "", "NotEnoughAccountKeys", 1),
                (shop.JOB, "TT", 61, 1),
                (shop.JOB, "TS", None, 1),
                (shop.RECEIPT, "TSS", None, 1),
            ):
                before, after = (call(pic, data, roles, error) for pic in images)
                self.assertLessEqual(after, before)
                if saved is not None:
                    self.assertEqual(before - after, saved)
