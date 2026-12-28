"""Check digit boundaries and signed bank effects against the prior division path."""
from random import Random
from struct import pack
import unittest
from unittest.mock import patch

from rb import division, ir
from rb.compiler import Compiler, compile_program
from rb.language import Program
from rb.profile import analyze
from test_compact_families import LiteSVM, execute, word


TOP = 2**128 - 1
MAX = 2**64 - 1
OPTIONS = dict(compact_math=True, register_alloc=True, typed_ranges=True, word_proofs=True,
               field_ranges=True, private_spills=True)
CHARGE = """program yield_units
checked integers
input value:u128 revision:u8
account pool signer mut owned period:u64 version:u8 units:u128 dust:u128
require pool.period <= 4398046511104 else 752
pool.version = revision
pool.units = value / u128(pool.period)
pool.dust = value % u128(pool.period)
require revision != 9 else 753
accept
"""
INVOICE = """program invoice
checked integers
input amount:u128
account state signer mut owned fee:u64 residue:u128
state.fee = u64((amount + 9999) / 10000)
state.residue = amount % 10000
accept
"""


def images(source, **flags):
    blob = ir.encode(source)
    opts = dict(OPTIONS, **flags)
    with patch.object(division, "bounded_division", return_value=False):
        baseline = compile_program(blob, **opts)[0]
    return baseline, compile_program(blob, **opts)[0]


class Policies(unittest.TestCase):
    def test_fallback_for_unknown_or_stale_bounds_and_legacy_profiles(self):
        changed = CHARGE.replace("revision:u8", "revision:u8 replacement:u64").replace(
            "pool.version = revision", "pool.version = revision\npool.period = replacement")
        for source in (CHARGE.replace(str(1 << 42), str((1 << 62)+1)), changed,
                       changed.replace(str(1 << 42), str(1 << 62))):
            self.assertEqual(*images(source))
        for flags in (dict(compact_math=False), dict(field_ranges=False)):
            self.assertEqual(*images(INVOICE, **flags))


@unittest.skipIf(LiteSVM is None, "solders required")
class BoundedDivision(unittest.TestCase):
    def verify(self, pair, data, initial, expected, budget=None):
        (a, old), (b, new) = (execute(image, data, initial) for image in pair)
        self.assertEqual(a, b)
        self.assertLessEqual(new, old)
        if budget is not None:
            self.assertLessEqual(new, budget)
        if isinstance(expected, int):
            self.assertIn(f"Custom({expected})", b[0])
            self.assertEqual(b[1], initial)
        else:
            self.assertEqual(b[:2], (None, expected))
        return old - new

    def test_all_digit_counts_divisor_zero_carry_and_late_failure(self):
        rng = Random(197)
        for bits in (32, 42, 48, 56, 60, 62):
            bound = 1 << bits
            source = CHARGE.replace(str(1 << 42), str(bound))
            pair = images(source)
            self.assertLess(len(pair[1]), len(pair[0]))
            compiler = Compiler(Program(ir.encode(source)), True)
            for key, value in OPTIONS.items():
                setattr(compiler, key, value)
            self.assertEqual(compiler.build()[0], pair[1])
            budget = analyze(compiler)["max_instructions"]
            cases = [(x, d, 2) for x in (0, MAX, 1 << 64, TOP)
                     for d in (0, 1, bound-1, bound)]
            # Largest possible partial dividend, just below D * 2**64.
            cases.extend([((bound << 64)-1, bound, 2), (TOP, bound+1, 9),
                          (TOP, bound, 9), (TOP, 0, 9)])
            if bits > 48:
                # The narrow loop can start before either full digit.
                # Include the fast route even under a wide static bound.
                cases.extend(((h << 64) + MAX, d, 2) for d in (3, bound)
                             for h in (1, (1 << 32)-1, 1 << 32))
            cases.extend((rng.getrandbits(128), rng.randrange(1, bound), 3) for _ in range(8))
            for amount, divisor, revision in cases:
                before = pack("<QB", divisor, 1) + word(7) + word(8)
                data = word(amount) + bytes([revision])
                error = 752 if divisor > bound else 11 if not divisor else 753 if revision == 9 else None
                expected = error or pack("<QB", divisor, revision) + word(amount//divisor) + word(amount%divisor)
                saved = self.verify(pair, data, before, expected, budget)
                if amount == TOP and divisor == bound:
                    self.assertGreater(saved, 0)

    def test_rounded_invoice_with_addition_and_narrowing_overflow(self):
        for unit in (10000, 10**18):
            source = INVOICE.replace("9999", str(unit-1)).replace("10000", str(unit))
            pair = images(source)
            self.assertLess(len(pair[1]), len(pair[0]))
            for amount in (0, 1, unit-1, unit, unit+1, 1 << 71, MAX*unit, MAX*unit+1, TOP-unit+1, TOP):
                fee = (amount + unit-1) // unit
                expected = 11 if fee > MAX else pack("<Q", fee) + word(amount % unit)
                saved = self.verify(pair, word(amount), bytes(24), expected)
                if amount == MAX*unit:
                    self.assertGreater(saved, 0)


if __name__ == "__main__":
    from scale.matrix.run import ROOT, inputs, measure_pair
    rows = []
    for program in inputs(set(range(1, 50))):
        source = (ROOT / program.path).read_bytes()
        pair = images(source.decode("utf8"))
        row = measure_pair(program, source, pair, {})
        if row["test_bytes"] > row["base_bytes"] or any(c["test_cu"] > c["base_cu"] for c in row["cases"]):
            raise ValueError(("cost regression", program.number))
        if pair[0] != pair[1]:
            print(program.path, len(pair[0]), len(pair[1]),
                  [(c["label"], c["base_cu"], c["test_cu"]) for c in row["cases"]])
        rows.append(row)
    cases = [c for r in rows for c in r["cases"]]
    print(len(rows), "programs", len(cases), "cases", sum(c["test_cu"] < c["base_cu"] for c in cases), "lower")
