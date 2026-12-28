"""Compare the checked high-product lowering with its unmodified fallback."""
from struct import pack
import unittest
from unittest.mock import patch

from rb import checked_wide, ir
from rb.compiler import compile_program
from test_compact_families import execute, LiteSVM, word


B, MAX = 1 << 32, (1 << 64) - 1
FEE = """program fee
checked integers
input amount:u64 rate:u64 valid:u8
account ledger signer mut owned accrued:u128
require rate <= 4294967295 else 741
ledger.accrued = u128(amount) * u128(rate)
require valid == 1 else 742
accept
"""
CHANGE = """program interest
checked integers
input amount:u64 next_rate:u64
account ledger signer mut owned rate:u64 accrued:u128
require ledger.rate <= 4294967295 else 741
ledger.rate = next_rate
ledger.accrued = u128(amount) * u128(ledger.rate)
accept
"""


def images(source, fast):
    blob = ir.encode(source)
    opts = dict(typed_ranges=True, word_proofs=True, field_ranges=True, compact_math=True,
                private_spills=True, register_alloc=True, wide_ratio=fast)
    # Isolate this one decision. Other field-range optimizations stay enabled.
    with patch.object(checked_wide, "bounded_high_product", return_value=False):
        baseline = compile_program(blob, **opts)[0]
    return baseline, compile_program(blob, **opts)[0]


def compare(programs, fast):
    from scale.matrix.run import ROOT, measure_pair
    for program in programs:
        source = (ROOT / program.path).read_bytes()
        pair = images(source.decode("utf8"), fast)
        yield measure_pair(program, source, pair, {})


@unittest.skipIf(LiteSVM is None, "solders required")
class WideFinance(unittest.TestCase):
    def test_both_orders_carry_and_rollback(self):
        reverse = FEE.replace("u128(amount) * u128(rate)", "u128(rate) * u128(amount)")
        for source in (FEE, reverse):
            for fast in (False, True):
                baseline, candidate = images(source, fast)
                self.assertLess(len(candidate), len(baseline))
                for x, y, valid, error in (
                        (0, B-1, 1, None), (MAX, 0, 1, None), (B-1, B-1, 1, None),
                        (B+1, B-1, 1, None), (B+2, B-1, 1, None), (MAX, B-1, 1, None),
                        (MAX, B, 0, 741), (MAX, MAX, 1, 741), (MAX, B-1, 0, 742)):
                    data = pack("<QQB", x, y, valid)
                    before = word(73)
                    old, cost = execute(baseline, data, before)
                    result, cu = execute(candidate, data, before)
                    self.assertEqual(result, old)
                    self.assertLessEqual(cu, cost)
                    if error:
                        self.assertIn(f"Custom({error})", result[0])
                        self.assertEqual(result[1], before)
                    else:
                        self.assertEqual(result[:2], (None, word(x*y)))
                    if x == MAX and y == B-1:
                        self.assertLess(cu, cost)

    def test_wider_or_replaced_factor_keeps_both_cross_terms(self):
        for fast in (False, True):
            baseline, candidate = images(CHANGE, fast)
            self.assertEqual(candidate, baseline)
            data = pack("<QQ", MAX, MAX)
            result, _ = execute(candidate, data, pack("<Q", 1) + word(73))
            self.assertEqual(result[:2], (None, pack("<Q", MAX) + word(MAX*MAX)))
            self.assertEqual(*images(FEE.replace(str(B-1), str(B)), fast))

    def test_price_and_governance_with_independent_oracles(self):
        from scale.matrix.run import inputs
        for fast in (False, True):
            ids = {27, 42}
            programs = [p for p in inputs(ids) if p.number in ids]
            self.assertEqual({p.number for p in programs}, ids)
            for row in compare(programs, fast):
                savings = [c["base_cu"] - c["test_cu"] for c in row["cases"]]
                self.assertLess(row["test_bytes"], row["base_bytes"])
                self.assertGreater(max(savings), 0)
                self.assertGreaterEqual(min(savings), 0)


if __name__ == "__main__":
    from scale.matrix.run import inputs
    for fast in (False, True):
        rows = list(compare(inputs(set(range(1, 50))), fast))
        savings = [c["base_cu"] - c["test_cu"] for r in rows for c in r["cases"]]
        print("wide_ratio", fast, "programs", len(rows), "signed cases", len(savings),
              "lower", sum(v > 0 for v in savings), "higher", sum(v < 0 for v in savings))
        for r in rows:
            if r["base_sha256"] != r["test_sha256"]:
                print(r["number"], r["path"], r["base_bytes"], r["test_bytes"],
                      [(c["label"], c["base_cu"], c["test_cu"]) for c in r["cases"]])
        if min(savings) < 0 or any(r["test_bytes"] > r["base_bytes"] for r in rows):
            raise ValueError("cost regression")
