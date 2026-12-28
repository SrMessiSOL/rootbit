"""Signed replay and independent checks for vault withdrawals and token configuration."""
from dataclasses import replace
from importlib.util import find_spec
from struct import pack, unpack_from
import unittest


@unittest.skipUnless(find_spec("solders"), "requires Foundation VM dependencies")
class TokenTransitions(unittest.TestCase):
    def test_effects_and_costs_under_both_scans(self):
        from scale.foundation import extra, rates, token_config
        for module, name, expected in (
            (rates, "anchor", (7, 15, 6, 19)), (rates, "core", (7, 15, 6, 19)),
            (token_config, "tree", (3, 10, 2, 0)), (token_config, "remove", (3, 7, 1, 0)),
            (token_config, "delegate", (3, 5, 1, 0)), (token_config, "amm", (3, 5, 2, 8)),
            (token_config, "unblock", (2, 6, 1, 0)),
        ):
            models = list(rates.trials(name) if module is rates else token_config.cases(name))
            self.assertEqual(len(models), len({m.name for m in models}))
            self.assertEqual(expected, (sum(c.error is None for c in models),
                                        sum(c.error is not None for c in models),
                                        sum(c.error is not None and len(c.calls) > 1 for c in models),
                                        sum(len(c.inner) for c in models)))
            baseline, candidate = module.build(name), module.build(name, compact_scan=True)
            self.assertLessEqual(len(candidate), len(baseline))
            for trial in models:
                with self.subTest(name=name, case=trial.name):
                    self.assertIsNone(trial.peer_error)
                    if trial.error is not None:
                        self.assertFalse(trial.changes)
                    tx = extra.signed(trial)
                    ordinary = extra.replay(baseline, trial, tx, trial.error)
                    self.assertLessEqual(extra.replay(candidate, trial, tx, trial.error), ordinary)

    def test_carry_and_clamping_without_relying_on_the_vm(self):
        from scale.foundation import rates
        for group, header in (("core", 2), ("anchor", 8)):
            cases = {c.name: c for c in rates.trials(group)}
            for name, expected in (("fractional refill", (2, 5, 1, 3)),
                                   ("saturation", (0, 0, 2, 0)),
                                   ("wide product", (0, (1 << 64)-3, 3, 3))):
                case = cases[name]
                account = case.calls[0].accounts[1].pubkey
                payload = case.changes[account].data
                self.assertEqual(unpack_from("<q", payload, header+73), (0,))
                first = unpack_from("<QQ", payload, header+98)
                second = unpack_from("<QQ", payload, header+131)
                self.assertEqual(first+second, expected)
            case = cases["refill once"]
            self.assertEqual(len(case.inner), 2)
            self.assertFalse(case.changes)
            self.assertEqual(case.error, 0 if group == "core" else 6000)

    def test_negative_controls_on_trace_and_balance(self):
        from scale.foundation import extra, rates, token_config
        c = next(x for x in rates.trials("core") if x.name == "rollback token CPI")
        self.assertEqual(c.inner[-1][-1], pack("<BQ", 3, 1))
        bad = replace(c, inner=c.inner[:-1])
        with self.assertRaisesRegex(ValueError, "unexpected transfer trace"):
            extra.replay(rates.build("core"), bad, extra.signed(bad), c.error)
        c = next(token_config.cases("unblock"))
        bad = replace(c, changes={})
        with self.assertRaisesRegex(ValueError, "account drift"):
            extra.replay(token_config.build("unblock"), bad, extra.signed(bad), c.error)
