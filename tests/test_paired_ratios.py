"""Compare paired and standalone division with identical checked lowering."""
from random import Random
from struct import pack
import unittest
from unittest.mock import patch

from rb.profile import analyze
from test_compact_families import LiteSVM, execute, word
from test_limb_division import METER, PRESS, ROUND, TOP, MASK, build, meter_cases, press_cases


def reverse(source, first, second):
    return source.replace(first + "\n" + second, second + "\n" + first)


REVERSE = reverse(ROUND, "inventory.ceil = (count + (u128(limit) - 1)) / u128(limit)",
                  "inventory.strict = (count - 1) / u128(limit)")
MUTABLE = METER.replace("meter.units = energy / quantum",
                        "var reading:u128 = energy\nmeter.units = reading / quantum\nreading = 77"
                        ).replace("energy % quantum", "reading % quantum")
STORAGE = METER.replace("energy / quantum", "meter.units / quantum").replace(
    "energy % quantum", "meter.units % quantum")
LOCAL = METER.replace("meter.units = energy / quantum",
                      "let reading:u128 = energy\nmeter.units = reading / quantum").replace(
    "energy % quantum", "reading % quantum")


def standalone(source, **policy):
    with patch("rb.paired_ratios.reuse", return_value=False):
        return build(source, **policy)[1]


class Scope(unittest.TestCase):
    def test_no_witness(self):
        for source in (
            reverse(METER, "meter.units = energy / quantum", "meter.residue = energy % quantum"),
            METER.replace("meter.units = energy / quantum",
                          "if stamp == 5\n    meter.units = energy / quantum\nend"),
            METER.replace("energy % quantum", "quantum % energy"),
            MUTABLE, STORAGE, ROUND.replace("count - 1", "count - 2"),
            ROUND.replace("limit:u64", "limit:u64 other:u64").replace(
                "(count - 1) / u128(limit)", "(count - 1) / u128(other)"),
            ROUND.replace("count + (u128(limit) - 1)", "count + (u128(limit) - 2)"),
        ):
            with self.subTest(source=source):
                self.assertEqual(build(source)[1], standalone(source))

    def test_other_policies(self):
        for opts in (dict(compact=True), dict(ranges=False), dict(optimize=False)):
            for source in (METER, PRESS, ROUND):
                self.assertEqual(build(source, **opts)[1], standalone(source, **opts))


@unittest.skipIf(LiteSVM is None, "install solders")
class PairedVM(unittest.TestCase):
    def replay(self, source, cases, size=32):
        before = standalone(source)
        compiler, after = build(source)
        self.assertLess(len(after), len(before))
        cap = analyze(compiler)["max_instructions"]
        initial = bytes([69])*size
        gains = []
        for message, expected in cases:
            with self.subTest(source=source, message=message.hex()):
                a, old = execute(before, message, initial)
                b, new = execute(after, message, initial)
                self.assertEqual(a, b)
                self.assertLessEqual(new, old)
                self.assertLessEqual(new, cap)
                gains.append(old-new)
                if isinstance(expected, int):
                    self.assertIn(f"Custom({expected})", b[0])
                    self.assertEqual(b[1], initial)
                else:
                    self.assertEqual(b[:2], (None, expected))
        self.assertGreater(sum(gains), 0)

    def test_wide_residual(self):
        rng = Random(9919)
        vectors = [
            (TOP, 1), (TOP, MASK), (TOP, 1 << 64), (TOP, (1 << 64)+1),
            (1 << 64, TOP), (TOP, TOP), (1 << 127, (1 << 64)+MASK),
            (0, 1 << 64), (TOP-1, TOP), (TOP-MASK, (1 << 65)-1),
        ]
        for bits in range(65, 129):
            vectors.append((rng.getrandbits(128), rng.getrandbits(bits) | (1 << (bits-1))))
        stamp = pack("<Q", 7)
        cases = [(word(n)+word(d)+stamp, stamp+word(n//d)+word(n%d)) for n, d in vectors]
        cases.extend(((word(0)+word(0)+bytes(8), 710),
                      (word(TOP)+word(0)+stamp, 11),
                      (word(TOP)+word(9)+pack("<Q", 99), 711)))
        self.replay(LOCAL, cases, 40)

    def test_narrow_residual(self):
        self.replay(PRESS, [
            (word(n)+pack("<Q", d), word(n//d)+word(n%d) if d else 11)
            for n in (0, 1 << 64, TOP-1, TOP)
            for d in (0, 1, 3, (1 << 32)+1, MASK)
        ])

    def test_cross_word_rounding(self):
        for source in (ROUND, REVERSE):
            cases = []
            for d in (0, 1, 3, 1 << 32, MASK):
                for n in (0, 1, d, d+1, TOP-d+1 if d else TOP, TOP):
                    expected = 11
                    if d and n and n+d-1 <= TOP:
                        expected = word((n+d-1)//d)+word((n-1)//d)
                    cases.append((word(n)+pack("<Q", d), expected))
            # The low word changes from MAX to zero. The upper quotient
            # must still be obtained from the newly adjusted high limb.
            for d in (1, 7, (1 << 32)+21):
                cases.append((word(d << 64)+pack("<Q", d), word(1 << 64)+word(MASK)))
            self.replay(source, cases)

    def test_mutation_uses_current_value(self):
        stamp = pack("<Q", 7)
        for source, n, expected in ((MUTABLE, 194, (19, 7)), (STORAGE, 194, (19, 9))):
            message = word(n)+word(10)+stamp
            initial = bytes(8)+word(n)+word(0)
            actual, _ = execute(build(source)[1], message, initial)
            self.assertEqual(actual[:2], (None, stamp+word(expected[0])+word(expected[1])))


def measurement(source, messages, size):
    control, current = standalone(source), build(source)[1]
    costs = []
    for message in messages:
        a, b = [execute(image, message, bytes(size)) for image in (control, current)]
        if a[0] != b[0] or b[1] > a[1]:
            raise ValueError("receipt or compute regression")
        costs.append((a[1], b[1]))
    return dict(cases=len(costs), prior_bytes=len(control), bytes=len(current),
                prior_cu=sum(a for a, _ in costs), cu=sum(b for _, b in costs),
                lower=sum(a > b for a, b in costs))


if __name__ == "__main__":
    import json

    amounts = [word(n)+word(d)+pack("<Q", 7) for n, d in meter_cases()]
    sheets = [word(n)+pack("<Q", d) for n, d in press_cases()]
    boxes = [word(n)+pack("<Q", d) for d in (0, 1, 3, 1 << 32, MASK)
             for n in (0, 1, d, d+1, TOP-d+1 if d else TOP, TOP)]
    print(json.dumps(dict(meter=measurement(METER, amounts, 40),
                          press=measurement(PRESS, sheets, 32),
                          up_first=measurement(ROUND, boxes, 32),
                          strict_first=measurement(REVERSE, boxes, 32)), indent=2))
