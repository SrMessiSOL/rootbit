"""Two-list D'Hondt allocation using a fixed opposing weight and ties to B.

This fixture was designed with knowledge of the bounded-ratio transformation.
Its independent domain and seat-by-seat oracle are functional evidence, not
an unseen third-party program or a reason to enable this option by default.

The UK Electoral Commission describes the highest-averages calculation:
https://www.electoralcommission.org.uk/guidance-candidates-and-agents-senedd-elections/verification-and-count/how-votes-will-be-counted/allocation-seats
This model specifies its own seat count, weighted ballots, fixed B and tie
rule. It does not attempt to implement a particular jurisdiction's rules.

A wins its j-th seat iff A/j > B/(256-j). Therefore the number of seats
won is the greatest j strictly less than 256*A/(A+B) for positive A.
Handle zero explicitly. The oracle never uses that identity or division.
"""
from hashlib import sha256
from importlib.util import find_spec
import json
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from tests.test_path_bounds import PROFILE, legacy

SEATS = 255
WEIGHT_B = 100_000_000_000_000_000
LIMIT = 4 * WEIGHT_B
MAX = (1 << 64) - 1
INITIAL = pack("<QQ", 15, 240)

SOURCE = """program assembly
input votes:u64 confirm:u8
account result signer mut owned first:u64 second:u64
require votes <= 400000000000000000 else 780
var elected = 0
if votes > 0
    let total = votes + 100000000000000000
    elected = muldiv_strict(votes,256,total)
end
result.first = elected
result.second = 255 - elected
require confirm == 1 else 781
accept
"""

TYPED = """program assembly
checked integers
input votes:u64 confirm:u8
account result signer mut owned first:u64 second:u64
require votes <= 400000000000000000 else 780
var elected:u64 = 0
if votes > 0
    let total:u64 = votes + 100000000000000000
    elected = u64((u128(votes) * u128(256) - 1) / u128(total))
end
result.first = elected
result.second = 255 - elected
require confirm == 1 else 781
accept
"""


def allocate(votes):
    a = b = 0
    for _ in range(SEATS):
        if votes * (b+1) > WEIGHT_B * (a+1):
            a += 1
        else:
            b += 1
    return a, b


def weights():
    # Probe rank boundaries, exact ties, the 64-bit product boundary
    # and the input cap. The seat assignment itself comes from allocate.
    values = {0, 1, LIMIT-1, LIMIT, LIMIT+1, MAX}
    for j in (1, 32, 64, 100, 127, 128, 129, 160, 192, 204):
        boundary = WEIGHT_B*j//(SEATS+1-j)
        values.update((boundary-1, boundary, boundary+1))
    values.update(((MAX >> 8)-1, MAX >> 8, (MAX >> 8)+1))
    return sorted(values)


def measure():
    from tests.test_compact_families import execute
    # Only the bounded policy changes. The scalar build does not use the
    # checked helper. Disable compact ratios explicitly in the typed pair
    # so a separate helper optimization cannot be credited to the bound.
    typed = ir.encode(TYPED)
    profiles = {
        "scalar": [legacy(SOURCE, level)[0] for level in (1, 2)],
        "typed": [compile_program(typed, path_bounds=True, bounded_ratios=flag,
                                  compact_ratios=False, **PROFILE)[0] for flag in (False, True)]
    }
    report = {}
    for name, images in profiles.items():
        rows = {"commit": [], "early": [], "rollback": []}
        for votes in weights():
            for confirm in (0, 1):
                data = pack("<QB", votes, confirm)
                error = 780 if votes > LIMIT else None if confirm else 781
                expected = INITIAL if error else pack("<QQ", *allocate(votes))
                status = (f"TransactionErrorInstructionError((0, Tagged(InstructionErrorCustom({error}))))"
                          if error else None)
                (a, old), (b, new) = [execute(i, data, INITIAL) for i in images]
                if a != b or b[:2] != (status, expected) or new > old:
                    raise ValueError((name, votes, confirm, "receipt or cost mismatch"))
                key = "early" if error == 780 else "rollback" if error else "commit"
                rows[key].append((old, new))
        result = dict(elf=[len(i) for i in images], sha256=[sha256(i).hexdigest() for i in images])
        for key, costs in rows.items():
            result[key] = dict(count=len(costs), lower=sum(b < a for a, b in costs),
                               before=sum(a for a, b in costs), after=sum(b for a, b in costs))
        report[name] = result
    return report


class Apportionment(unittest.TestCase):
    def test_cutoff_tie_goes_to_second_list(self):
        self.assertEqual(allocate(0), (0, 255))
        self.assertEqual(allocate(WEIGHT_B), (127, 128))
        self.assertEqual(allocate(WEIGHT_B+1), (128, 127))

    @unittest.skipUnless(find_spec("solders") and find_spec("z3"), "signed VM and Z3 required")
    def test_denominator_snapshots_and_invalidation(self):
        from tests.test_compact_families import execute
        # A copied denominator retains the original value even if its
        # intermediate is reassigned later. Changing the numerator breaks
        # the link. A change on one incoming edge must invalidate it too.
        template = SOURCE.replace(
            "    let total = votes + 100000000000000000",
            """    var weight = votes
    var total = weight + 100000000000000000
{before}
    let snapshot = total
    let copy = snapshot
{after}""").replace("muldiv_strict(votes,256,total)", "muldiv_strict(weight,256,copy)")
        for before, after, stable in (
            ("", "", True),
            ("", "    total = 0", True),
            ("    total = 0", "", False),
            ("", "    weight = 0", False),
            ("    if confirm == 1\n        total = 0\n    end", "", False),
            ("", "    if confirm == 1\n        weight = weight - 1\n    end", False),
            ("", "    for i in 0..2\n        weight = weight - 1\n    done", False),
        ):
            with self.subTest(before=before, after=after):
                source = template.format(before=before, after=after)
                base, candidate = (legacy(source, level)[0] for level in (1, 2))
                if stable:
                    self.assertLess(len(candidate), len(base))
                else:
                    self.assertEqual(candidate, base)
                for votes, confirm in ((1, 1), (WEIGHT_B+1, 1), (WEIGHT_B, 0)):
                    data = pack("<QB", votes, confirm)
                    r, cost = execute(base, data, INITIAL)
                    s, cu = execute(candidate, data, INITIAL)
                    self.assertEqual(r, s)
                    self.assertLessEqual(cu, cost)
                    if stable and confirm:
                        self.assertEqual(s[:2], (None, pack("<QQ", *allocate(votes))))
                    if not stable and votes == 1:
                        # Zero divisor, strict zero product or loop underflow
                        # in the compact-error scalar profile.
                        self.assertIn("Custom(1)", s[0])
                        self.assertEqual(s[1], INITIAL)
                    if not confirm:
                        self.assertIsNotNone(s[0])
                        self.assertEqual(s[1], INITIAL)

    @unittest.skipUnless(find_spec("solders") and find_spec("z3"), "signed VM and Z3 required")
    def test_bounded_allocation(self):
        results = measure()
        for r in results.values():
            self.assertLess(r["elf"][1], r["elf"][0])
            self.assertEqual(r["early"]["count"], 4)
            self.assertEqual(r["commit"]["count"], len(weights())-2)
            self.assertEqual(r["rollback"]["count"], len(weights())-2)
            self.assertGreater(r["commit"]["lower"], 0)
            self.assertGreater(r["rollback"]["lower"], 0)


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
