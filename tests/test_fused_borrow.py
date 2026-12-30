"""Check actual signed results against independent, exact Python integers."""
from importlib.util import find_spec
import unittest

from rb import ir
from rb.dispatch import bundle
import test_word_quotients as words


BASE = dict(words.PROFILES["frame"], source_reuse=True, scalar_cleanup=True)
TRIAL = dict(BASE, fused_borrow=True)


class FusedBorrow(unittest.TestCase):
    def test_explicit_policy_and_fallbacks(self):
        route = [(3, words.prior.REBATE)]
        for bad in (dict(fused_borrow=True), dict(BASE, fused_borrow=1)):
            with self.assertRaisesRegex(ValueError, "fused borrow requires word quotients"):
                bundle(route, **bad)
        with self.assertRaisesRegex(ValueError, "fused borrow requires word quotients"):
            ir.encode_typed(words.prior.REBATE, fused_borrow=True)
        self.assertEqual(bundle(route, **BASE), bundle(route, fused_borrow=False, **BASE))
        stmt = "ledger.amount = mul_div_floor(units, rate, scale)"
        loops = "".join(f"for idx{i} in 0..1\n" for i in range(6))
        for replacement in (stmt.replace("rate", "7"), loops + stmt + "\n" + "done\n"*6):
            source = words.prior.REBATE.replace(stmt, replacement)
            self.assertNotEqual(source, words.prior.REBATE)
            self.assertEqual(bundle([(3, source)], **BASE), bundle([(3, source)], **TRIAL))

    @unittest.skipUnless(find_spec("solders"), "requires signed LiteSVM")
    def test_support_and_cost(self):
        vm = words.prior.QuotientPrefix()
        for tag, source in words.prior.PROGRAMS.items():
            with self.subTest(operands=tag):
                cases = [*words.prior.cases(tag), *words.boundaries(tag), *words.seeded(tag, 256)]
                before, after = [bundle([(tag, source)], **opts) for opts in (BASE, TRIAL)]
                self.assertEqual(after, bundle([(tag, source)], **TRIAL))
                old, new = [vm.replay(tag, image, cases) for image in (before, after)]
                delta = []
                for a, b in zip(old, new, strict=True):
                    self.assertEqual(a, dict(b, cu=a["cu"]), a["name"])
                    delta.append(b["cu"] - a["cu"])
                print("fused_borrow", tag, "inputs", len(delta), "ELF", len(before), len(after),
                      "CU", sum(r["cu"] for r in old), sum(r["cu"] for r in new),
                      "max delta", max(delta), flush=True)
                self.assertLess(len(after), len(before))
                self.assertLessEqual(max(delta), 0)
                self.assertLess(min(delta), 0)
                wrong = source.replace("units, rate, scale", "units, units, scale").replace(
                    "shares, value, liquid", "shares, shares, liquid")
                self.assertNotEqual(source, wrong)
                with self.assertRaisesRegex(AssertionError, "wrong state fraction"):
                    vm.replay(tag, bundle([(tag, wrong)], **TRIAL), cases[:1])
