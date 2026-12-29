"""The validation controls stay outside shared cost totals."""
from dataclasses import replace
from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class ValidationParity(unittest.TestCase):
    def test_contract_and_order(self):
        from scale.foundation.parity import run
        for name, expected in (("unblock", (8, 13)), ("rates", (22, 20))):
            base = run.base_cases(name)
            controls = list(run.guard_cases(name))
            self.assertEqual((len(base), len(controls)), expected)
            self.assertTrue(all(c.error is not None for c in controls))
            images = {key: run.compile_image(name, **opts)[0] for key, opts in (
                ("ordinary", {}), ("compact", dict(compact_scan=True)),
                ("inline", dict(compact_scan=True, inline_bump=True)))}
            observed = [run.measured(images, group) for group in (base, controls)]
            self.assertEqual([run.inventory(r) for r in observed], run.PINS[name])
            with self.assertRaisesRegex(ValueError, "repeated comparison"):
                run.inventory(observed[0] + observed[0][:1])

    def test_reject_incorrect_policy_or_trace(self):
        from scale.foundation.parity import run
        image = run.compile_image("rates")[0]
        sample = run.base_cases("rates")[0]
        bad = next(c for c in run.guard_cases("rates") if c.name == "bump before marker")
        for case in (replace(bad, error="InvalidAccountData"), replace(sample, inner=()),
                     replace(sample, changes={}), replace(sample, peer_error=1)):
            with self.assertRaises(ValueError):
                run.measured({"test": image}, [case])
