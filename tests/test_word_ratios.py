"""Independent checked-word ratio controls, including error order and rollback."""
from random import Random
from struct import pack
import unittest
from unittest.mock import patch

from rb import ir, opt
from rb.compiler import Compiler
from rb.dispatch import bundle
from rb.language import Program
from test_compact_families import LiteSVM, execute


SURVEY = """program survey
checked integers
input tag:u8 x:u64 y:u64 d:u64 marker:u64
account page signer mut owned original:u64 result:u64 note:u64
require marker != 0 else 701
page.original = x
page.result = u64(({numerator}) / u128(d))
page.note = marker
require marker != 2 else 702
accept
"""
NUMERATORS = ("u128(x) * u128(y)", "u128(x) * u128(y) + (u128(d) - 1)",
              "u128(x) * u128(y) - 1")
LEVY = """program levy
checked integers
input gross:u64 rate:u64
account tally signer mut owned bottom:u64 top:u64
require rate <= 10000 else 704
tally.bottom = u64(u128(gross) * u128(rate) / u128(10000))
tally.top = u64((u128(rate) * u128(gross) + (u128(10000) - 1)) / u128(10000))
accept
"""
BATCH = """program estimate
checked integers
input x:u64 y:u64 d:u64 seed:u64 suffix:u64
account state signer mut owned start:u64 middle:u64 finish:u64
let a:u64 = seed + 1
let b:u64 = seed + 2
let c:u64 = seed + 3
let e:u64 = seed + 4
var total:u64 = seed
for n in 0..3
    if n == 1
        total = total + u64((u128(y) * u128(x) + (u128(d) - 1)) / u128(d))
    else
        total = total + u64(u128(x) * u128(y) / u128(d))
    end
done
state.start = a + b
state.middle = total
state.finish = c + e + suffix
accept
"""
OPTIONS = dict(typed_ranges=True, register_alloc=True, compact_math=True)
B = 1 << 32
MAX = opt.MAX


def build(text):
    c = Compiler(Program(ir.encode(text)))
    c.register_alloc = c.typed_ranges = c.compact_math = True
    image = c.build()[0]
    return c, image


def pair(text):
    with patch("rb.ratio.checked_words", return_value=False):
        prior = build(text)[1]
    return prior, build(text)[1]


class WordLowering(unittest.TestCase):
    def test_rate_must_be_proved_on_every_path(self):
        c, _ = build(LEVY)
        self.assertFalse(c.ratios)
        for guard in ("", "require rate <= 10001 else 704",
                      "if gross > 3\n    require rate <= 10000 else 704\nend"):
            c, _ = build(LEVY.replace("require rate <= 10000 else 704", guard))
            self.assertEqual(c.ratios, {"muldiv", "muldiv_up"})

    def test_stays_private_when_outlining(self):
        routes = [(1, SURVEY.format(numerator=NUMERATORS[0]))]
        for opts in (dict(OPTIONS, outline=True), dict(OPTIONS, typed_ranges=False)):
            with patch("rb.ratio.checked_words", return_value=False):
                prior = bundle(routes, **opts)
            self.assertEqual(prior, bundle(routes, **opts))

    def test_restore_immutable_input_pointer(self):
        c, _ = build(BATCH)
        calls = [i for i, insn in enumerate(c.insns) if insn[-1] == "local ratio"]
        self.assertGreaterEqual(len(calls), 2)
        for pc in calls:
            self.assertEqual(c.insns[pc+1][:2], (0x55, 5))
            self.assertEqual(c.insns[pc+2][:3], (0xbf, 2, 0))
            self.assertEqual(c.insns[pc+3][:4], (0x79, 0, 10, c.in_data))
        writes = [pc for pc, (op, dst, _, off, _, _) in enumerate(c.insns)
                  if op == 0x7b and dst == 10 and off == c.in_data]
        self.assertEqual(len(writes), 1)
        self.assertLess(writes[0], calls[0])


@unittest.skipIf(LiteSVM is None, "solders required")
class Transactions(unittest.TestCase):
    def check(self, images, message, expected, size, *, gain=False):
        initial = bytes([0x89]) * size
        (a, old), (b, new) = [execute(image, message, initial) for image in images]
        self.assertEqual(a, b)
        if isinstance(expected, int):
            self.assertIn(f"Custom({expected})", b[0])
            self.assertEqual(b[1], initial)
        else:
            self.assertEqual(b[:2], (None, expected))
        if gain:
            self.assertLess(new, old)

    def test_three_rounding_modes(self):
        routes = [(tag, SURVEY.format(numerator=n)) for tag, n in enumerate(NUMERATORS, 1)]
        with patch("rb.ratio.checked_words", return_value=False):
            prior = bundle(routes, long_dispatch=True, **OPTIONS)
        current = bundle(routes, long_dispatch=True, **OPTIONS)
        self.assertLess(len(current), len(prior))
        cases = [
            (1, 2, 0), (0, 9, 4), (MAX, MAX, MAX), (MAX, MAX, MAX-1),
            (MAX, 2, 1), (1, MAX, 1), (MAX, B-1, B-1), (MAX, B, B),
            (MAX, B+1, B+1), (B, B, B-1), (B, B, 3), (B, B, 1 << 63),
            (B-1, B-1, 7), (B+1, B+1, 1), (MAX-1, MAX-1, MAX),
            # Normalized division requiring two corrections in both digits.
            (9683508855931586044, 18409361075104003803, 10628387742051002484),
        ]
        rng = Random(71)
        cases.extend((rng.getrandbits(64), rng.getrandbits(64), rng.getrandbits(64))
                     for _ in range(32))
        for tag in (1, 2, 3):
            def send(x, y, d, marker, expected):
                self.check((prior, current), pack("<BQQQQ", tag, x, y, d, marker),
                           expected, 24, gain=marker != 0)
            for x, y, d in cases:
                adjusted = x*y + (0, d-1, -1)[tag-1]
                q = adjusted // d if d else -1
                expected = pack("<QQQ", x, q, 97) if 0 <= q <= MAX else 11
                with self.subTest(tag=tag, x=x, y=y, d=d):
                    send(x, y, d, 97, expected)
            send(MAX, MAX, 0, 0, 701)
            send(MAX, MAX, 0, 2, 11)
            send(MAX, MAX, MAX, 2, 702)

    def test_bounded_fee_and_rollback(self):
        for denominator in (10000, (1 << 31)-1):
            images = pair(LEVY.replace("10000", str(denominator)))
            self.assertLess(len(images[1]), len(images[0]))
            for gross in (0, 1, denominator-1, denominator, MAX-1, MAX):
                for rate in (0, 1, denominator-1, denominator, denominator+1):
                    lo, r = divmod(gross * rate, denominator)
                    expected = 704 if rate > denominator else pack("<QQ", lo, lo + bool(r))
                    self.check(images, pack("<QQ", gross, rate), expected, 16,
                               gain=rate <= denominator)

    def test_loop_calls_and_live_values(self):
        images = pair(BATCH)
        self.assertLess(len(images[1]), len(images[0]))
        for x, y, d, seed in ((19, 7, 5, 11), (B+1, B+1, B, 79),
                              (MAX, MAX, MAX, 12), (MAX, 0, 0, 9), (0, 0, 1, MAX)):
            lo, r = divmod(x*y, d or 1)
            total = seed + 3*lo + bool(r)
            expected = (11 if d == 0 or total > MAX or seed == MAX
                        else pack("<QQQ", 2*seed+3, total, 2*seed+7+13))
            self.check(images, pack("<QQQQQ", x, y, d, seed, 13), expected, 24,
                       gain=seed != MAX)
