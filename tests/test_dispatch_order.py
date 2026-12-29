"""Costs of appending a selector while keeping earlier comparisons in place."""

from importlib.util import find_spec
from struct import pack
import unittest

from rb.dispatch import bundle
import test_compact_families as meter
import test_dispatch_envelope as shop


class DispatchOrder(unittest.TestCase):
    def test_exact_permutation(self):
        routes = [(1, shop.SET), (0, shop.FINISH)]
        with self.assertRaisesRegex(ValueError, "decode_first"):
            bundle(routes, dispatch_order=(0, 1))
        for bad in ((), (0,), (1, 1), (0, 1, 1), (0, 2), (0, True), (0, 1.0),
                    (0, [1]), "01", {0, 1}, {0: 0, 1: 1}, bytes([0, 1])):
            with self.subTest(order=bad), self.assertRaisesRegex(ValueError, "dispatch_order"):
                bundle(routes, decode_first=True, dispatch_order=bad)
        default = bundle(routes, decode_first=True)
        self.assertEqual(default, bundle(routes, decode_first=True, dispatch_order=[0, 1]))
        self.assertNotEqual(default, bundle(routes, decode_first=True, dispatch_order=(1, 0)))

    @unittest.skipUnless(find_spec("z3"), "z3 required")
    def test_linked_order(self):
        from tools.check_bundle import check_bundle
        routes = [(7, meter.SENSOR), (7, meter.FIXED), (0, meter.FIXED)]
        opts = meter.wire(meter.SENSOR)
        image = bundle(routes, **opts, dispatch_order=(7, 0))
        report = check_bundle(routes, image, **opts, dispatch_order=(7, 0))
        self.assertEqual(len(report["handlers"][0]["sites"]), 1)
        with self.assertRaisesRegex(ValueError, "link recipe"):
            check_bundle(routes, image, **opts)

    @unittest.skipIf(shop.LiteSVM is None, "solders required")
    def test_shop_first_errors_and_rollback(self):
        reset = shop.SET.replace("u64(limit)", "u64(limit) + 1")
        opts = dict(decode_first=True, errors=shop.ERR)
        original = bundle(shop.ROUTES, **opts)
        routes = [*shop.ROUTES, (2, reset)]
        ascending = bundle(routes, **opts)
        appended = bundle(routes, **opts, dispatch_order=(11, 12, 13, 2))
        self.assertEqual(len(appended), len(ascending))
        call = shop.OnChainEnvelope().check_call
        for message, roles, error in (
                (shop.JOB, "TS", None), (shop.RECEIPT, "TSS", None),
                (shop.JOB[:-1], "", "InvalidInstructionData"),
                (shop.JOB, "", "NotEnoughAccountKeys"), (shop.JOB, "TT", 61),
                (pack("<BQ", 11, 9), "TS", 72),
                (b"", "", "InvalidInstructionData"), (b"\xff", "", "InvalidInstructionData")):
            with self.subTest(message=message, roles=roles):
                old, new, stable = [call(image, message, roles, error)
                                    for image in (original, ascending, appended)]
                self.assertEqual(new - old, int(bool(message)))
                self.assertEqual(stable - old, int(message == b"\xff"))
        new, stable = [call(image, bytes([2, 8]), "S", expected=(3, 9))
                       for image in (ascending, appended)]
        self.assertEqual(stable - new, 3)

    @unittest.skipIf(meter.LiteSVM is None, "solders required")
    def test_meter_capacity_and_work(self):
        initial = b"x" * 16
        opts = dict(**meter.wire(meter.SENSOR), compact_scan=True,
                    typed_ranges=True, long_dispatch=True)
        for count in (4, 16, 64):
            # Two wire shapes share the last selector. The new tag adds
            # no handler body, isolating the cost of the dispatcher.
            tags = tuple(range(1, count + 1))
            routes = [(tag, meter.SENSOR) for tag in tags] + [(count, meter.FIXED)]
            original = bundle(routes, **opts)
            routes.append((0, meter.FIXED))
            ascending = bundle(routes, **opts)
            appended = bundle(routes, **opts, dispatch_order=(*tags, 0))
            self.assertEqual(len(ascending), len(appended))
            for message, expected in (
                    (bytes([count]), bytes(8) + initial[8:]),
                    (bytes([1, 1, 8, 0]), pack("<QQ", 8, 8)),
                    (bytes([count, 2, 6, 0, 4, 0]), pack("<QQ", 10, 5)),
                    (bytes([count, 1, 8]), None)):
                with self.subTest(count=count, message=message):
                    (a, old), (b, new), (c, stable) = [
                        meter.execute(image, message, initial)
                        for image in (original, ascending, appended)]
                    self.assertEqual(a, b)
                    self.assertEqual(a, c)
                    self.assertEqual(a[0] is None, expected is not None)
                    self.assertEqual(a[1], initial if expected is None else expected)
                    self.assertEqual(new - old, 1)
                    self.assertEqual(stable, old)
            (a, new), (b, stable) = [meter.execute(image, b"\x00", initial)
                                     for image in (ascending, appended)]
            self.assertEqual(a, b)
            self.assertIsNone(a[0])
            self.assertEqual(a[1], bytes(8) + initial[8:])
            self.assertEqual(stable - new, count)
