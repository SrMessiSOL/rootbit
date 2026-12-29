"""An explicitly public refund and a required signer can share one image."""
from copy import deepcopy
from importlib.util import find_spec
import unittest

from rb.dispatch import bundle

if find_spec("solders"):
    from scale.matrix import lean_close, lean_market


@unittest.skipUnless(find_spec("solders"), "solders required")
class MarketClose(unittest.TestCase):
    def test_reject_changed_recipe_and_reference(self):
        with self.assertRaisesRegex(ValueError, "already integrated"):
            lean_market.extend([(26, "placeholder")], lean_close.OPTIONS)
        with self.assertRaisesRegex(ValueError, "incompatible"):
            lean_market.extend([], {"errors": {"mut.market": 17}})
        with self.assertRaisesRegex(ValueError, "ordered selector"):
            lean_market.extend([], {"dispatch_order": set()})
        with self.assertRaisesRegex(ValueError, "unexpected Lean"):
            lean_market.histories(b"", b"wrong reference")

    @unittest.skipUnless(find_spec("z3"), "z3 required")
    def test_both_refund_policies(self):
        from tools.check_bundle import check_bundle

        source = lean_close.SOURCE.read_text(encoding="utf-8")
        options = dict(lean_close.OPTIONS, header_guards={source: 2}, dispatch_order=(19,))
        original = deepcopy(options)
        routes, flags = lean_market.extend([(19, source)], options)
        self.assertEqual(options, original)
        self.assertEqual(flags["dispatch_order"], (19, 26))
        self.assertEqual(flags["header_guards"], {s: 2 for _, s in routes})
        joined = bundle(routes, **flags)
        report = check_bundle(routes, joined, reads=True, **flags)
        policy = {tuple(h["selectors"]): (h["fixed_close"]["public_refund"],
                                          h["fixed_close"]["recipient_signer"])
                  for h in report["handlers"]}
        self.assertEqual(policy, {(19,): (False, True), (26,): (True, False)})
        isolated, _ = lean_market.build()
        cases = list(lean_market.cases())
        self.assertEqual(len(cases), 50)
        self.assertEqual(sum("unsigned" not in c.flags for c in cases), 1)
        for case in cases:
            with self.subTest(case=case.name):
                (old, cu), (new, after) = [
                    lean_close.execute(image, case, tag=26, record=lean_market.market_data)
                    for image in (isolated, joined)]
                self.assertEqual(old, new)
                self.assertEqual(after - cu, 1 + int("again" in case.flags))
        # Keeping the public variant must never relax the original policy.
        unsigned = next(c for c in lean_close.cases() if c.name == "missing signer")
        lean_close.execute(joined, unsigned)
