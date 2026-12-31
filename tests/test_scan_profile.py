"""Signed checks for the last selector's account count and error precedence."""
from struct import pack
import unittest

from rb.build_profile import DISPATCH
from rb.dispatch import bundle
from tests import test_compact_families as meter, test_dispatch_envelope as shop
from tests.test_account_lookup import QUOTE


def builds(routes, **options):
    for enabled in (False, True):
        layout = []
        image = bundle(routes, **dict(DISPATCH, arity_fallthrough=enabled), **options, _layout=layout)
        yield image, image[120 + 8 * layout[0][2]:]


class ScanPolicy(unittest.TestCase):
    def test_opt_in(self):
        for change in (dict(arity_fallthrough=1), dict(compact_scan=False), dict(operand_reuse=False)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "arity fallthrough"):
                bundle(shop.ROUTES, **dict(DISPATCH, **change))
        for opts in ({}, dict(decode_first=True, compact_scan=True),
                     {k: v for k, v in DISPATCH.items() if k != "arity_fallthrough"}):
            self.assertEqual(bundle(shop.ROUTES, **opts), bundle(shop.ROUTES, **opts, arity_fallthrough=False))

    def test_last_selector_needs_one_fixed_target(self):
        counted = meter.wire(meter.SENSOR)["counted_inputs"]
        for routes, options in (
            ([(11, shop.FINISH), (11, shop.ACK)], {}),
            ([(11, shop.FINISH), (11, shop.SET)], dict(wire_variants=True)),
            ([(11, shop.FINISH), (11, shop.SET)], dict(trailing_inputs={shop.SET, shop.FINISH})),
            ([(11, meter.SENSOR)], dict(wire_variants=True, counted_inputs=counted)),
            ([(11, QUOTE)], {}),
        ):
            with self.subTest(options=options):
                old, new = builds(routes, **options)
                self.assertEqual(old, new)


@unittest.skipIf(shop.LiteSVM is None, "requires signed LiteSVM")
class ScanReceipts(unittest.TestCase):
    def compare(self, vectors, **options):
        (old, first), (new, second) = builds(shop.ROUTES, **options)
        self.assertEqual(len(old) - len(new), 8)
        self.assertEqual(first, second, "handler and shared bytes changed")
        call = shop.OnChainEnvelope().check_call
        for message, roles, flags, error, saving in vectors:
            with self.subTest(message=message, roles=roles, flags=flags):
                before, after = (call(image, message, roles, error, flags=flags) for image in (old, new))
                self.assertEqual(before - after, saving)

    def test_exact_count(self):
        # The last selector in the given order is 11, even though 13 is largest.
        # Width precedes arity. Once admitted, even rejected handlers save one jump.
        for long in (False, True):
            with self.subTest(long=long):
                self.compare([
                    (b"", "", "", "InvalidInstructionData", 0),
                    (b"\xff" + shop.JOB[1:], "", "", "InvalidInstructionData", 0),
                    (b"\xff" + shop.JOB[1:], "TS", "", "InvalidInstructionData", 0),
                    (shop.JOB[:-1], "", "", "InvalidInstructionData", 0),
                    (shop.JOB + b"x", "TSX", "", "InvalidInstructionData", 0),
                    (shop.JOB, "", "", "NotEnoughAccountKeys", 0),
                    (shop.JOB, "T", "", "NotEnoughAccountKeys", 0),
                    (shop.JOB, "TSX", "", "InvalidArgument", 0),
                    (shop.JOB, "TS", "", None, 1),
                    (shop.JOB, "TT", "", 61, 1),
                    (shop.JOB, "TS", "unsigned", 62, 1),
                    (shop.JOB, "TS", "readonly", 63, 1),
                    (pack("<BQ", 11, 9), "TS", "", 72, 1),
                    (shop.RECEIPT, "TSS", "", None, 0),
                    (shop.RECEIPT, "TS", "", "NotEnoughAccountKeys", 0),
                    (shop.QUOTA, "SX", "", "InvalidArgument", 0),
                ], errors=dict(shop.ERR, extra_accounts="InvalidArgument"),
                   long_dispatch=long, dispatch_order=(13, 12, 11))

    def test_extra_roles_and_duplicate_records(self):
        self.compare([
            (b"\xff", "TSS", "", "InvalidInstructionData", 0),
            (shop.RECEIPT, "TS", "", "NotEnoughAccountKeys", 0),
            (shop.RECEIPT, "TSS", "", None, 1),
            (shop.RECEIPT, "TSSXYXT", "", None, 1),
            (shop.RECEIPT, "TST", "", 61, 1),
            (shop.JOB, "TSXX", "", None, 0),
        ], errors=shop.ERR, allow_extra_accounts=True)

    def test_default_rejection_and_trailing_bytes(self):
        self.compare([
            (b"\xff" + shop.RECEIPT[1:], "TSS", "", 8, 0),
            (shop.RECEIPT, "TSSX", "", 1, 0),
            (shop.RECEIPT, "", "", 1, 0),
            (shop.RECEIPT + b"x", "TSS", "", None, 1),
            (shop.RECEIPT[:-1], "", "", 8, 0),
        ], trailing_inputs={shop.ACK})
