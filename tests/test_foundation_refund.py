"""Verify the refund contract before comparing against the pinned Foundation programs."""
from dataclasses import replace
from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("solders"), "LiteSVM required")
class Refund(unittest.TestCase):
    def test_compact_scan_preserves_signed_effects_and_rollback(self):
        from scale.foundation import refund as r
        expected = {"success": (None, None, 2), "empty": (None, None, 2),
                    "unsigned": (0, 3, 0), "wrong destination": (0, 10, 0),
                    "close denied": (0, 4, 2), "rollback": (1, 1, 2)}
        self.assertCountEqual(expected, r.TRIALS)
        # The two Core variants share a Rootbit layout and program ID.
        for framework in ("anchor", "native"):
            original, compact = (r.build(framework, compact_scan=b) for b in (False, True))
            self.assertLessEqual(len(compact), len(original))
            for name, result in expected.items():
                with self.subTest(framework=framework, name=name):
                    model = r.trial(framework, name)
                    a, b = (r.measure(image, model) for image in (original, compact))
                    self.assertEqual((a["error_index"], a["error"], a["cpis"]), result)
                    self.assertEqual(a["before_sha256"] == a["after_sha256"], a["error"] is not None)
                    self.assertEqual(a, dict(b, cu=a["cu"]))
                    self.assertLessEqual(b["cu"], a["cu"])

    def test_trace_and_effect_oracles_reject_drift(self):
        from scale.foundation import refund as r
        image = r.build("native")
        case = r.trial("native", "success")
        for trace in (case.inner[:-1], case.inner[::-1], r.trial("native", "empty").inner):
            with self.assertRaisesRegex(ValueError, "transfer trace"):
                r.measure(image, replace(case, inner=trace))
        with self.assertRaisesRegex(ValueError, "account drift"):
            r.measure(image, replace(case, changes={}))

    def test_anchor_discriminator_and_adapted_input_scope(self):
        from scale.foundation import refund as r
        for framework in ("anchor", "native", "pinocchio"):
            case = r.trial(framework, "success")
            peer = r.trial(framework, "success", upstream=True)
            self.assertEqual(case.accounts, peer.accounts)
            self.assertEqual(case.changes, peer.changes)
            self.assertNotEqual(bytes(r.extra.signed(case)), bytes(r.extra.signed(peer)))
            self.assertEqual(case.inner == peer.inner, framework == "anchor")
        case = r.trial("anchor", "success")
        offer = case.calls[0].accounts[0].pubkey
        acc = case.accounts[offer]
        invalid = r.Account(acc.lamports, bytes(8) + acc.data[8:], acc.owner)
        malformed = replace(case, accounts=case.accounts | {offer: invalid}, changes={}, error=3002, inner=())
        r.measure(r.build("anchor"), malformed)
