"""Keep the extra timelock identity check and differences in rejection codes visible."""
from dataclasses import replace
from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("solders"), "requires the Foundation VM dependencies")
class CancelTests(unittest.TestCase):
    def test_abi_delta_and_effects_for_both_programs(self):
        from scale.foundation import cancel as t
        for framework, expected in (("anchor", 14), ("pinocchio", 15)):
            base, scan = t.build(framework), t.build(framework, compact_scan=True)
            cases = list(t.trials(framework))
            self.assertEqual(len(cases), expected)
            self.assertEqual(len({c.name for c in cases}), expected)
            self.assertEqual(sum(c.error is None for c in cases), 4)
            self.assertLess(len(scan), len(base))
            for trial in cases:
                with self.subTest(framework=framework, case=trial.name):
                    peer = t.original(trial)
                    self.assertEqual(peer.accounts, trial.accounts)
                    self.assertEqual(peer.changes, trial.changes)
                    self.assertEqual(len(trial.calls), len(peer.calls))
                    for a, b in zip(trial.calls, peer.calls):
                        self.assertEqual(a.accounts, b.accounts)
                        self.assertEqual(a.program_id, b.program_id)
                        self.assertEqual(a.data[:-8], b.data)
                    self.assertEqual(len(bytes(t.signed(trial))) - len(bytes(t.signed(peer))), 8 * len(peer.calls))
                    if trial.error is not None:
                        self.assertFalse(trial.changes)
                    tx = t.signed(trial)
                    self.assertLess(t.replay(scan, trial, tx, trial.error), t.replay(base, trial, tx, trial.error))

    def test_index_is_checked_and_refunds_restore(self):
        from scale.foundation import cancel as t
        for framework in ("anchor", "pinocchio"):
            cases = {c.name: c for c in t.trials(framework)}
            first = cases["withdrawal"]
            invalid = t.bad_index(first)
            self.assertEqual(t.original(first).calls, t.original(invalid).calls)
            self.assertNotEqual(first.calls, invalid.calls)
            for scan in (False, True):
                image = t.build(framework, compact_scan=scan)
                self.assertEqual(t.receipt(image, invalid)["error"], "InvalidSeeds")
                receipt = t.receipt(image, cases["rollback wrong vault"])
                self.assertEqual(receipt["before_sha256"], receipt["after_sha256"])
                self.assertEqual(receipt["error_index"], 1)
                good = cases["two refunds"]
                self.assertEqual(good.changes[t.FUND].lamports, t.CASH + 6_000_019)
                with self.assertRaisesRegex(ValueError, "account drift"):
                    t.replay(image, replace(good, changes={}), t.signed(good), None)

    def test_pinocchio_differences_stay_explicit(self):
        from scale.foundation import cancel as t
        self.assertEqual({c.name: (c.error, c.peer_error) for c in t.trials("pinocchio")
                          if c.peer_error is not None},
                         {"wrong admin": (17, "IncorrectAuthority"),
                          "foreign vault": ("IllegalOwner", "InvalidAccountOwner"),
                          "foreign proposal": ("IllegalOwner", "InvalidAccountOwner")})
        self.assertFalse(any(c.peer_error is not None for c in t.trials("anchor")))
