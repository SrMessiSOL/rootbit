"""Dynamic two-word divisors. Python integers supply the post-state oracle."""
from hashlib import sha256
from pathlib import Path
from random import Random
from struct import pack
import unittest
from unittest.mock import patch

from rb import division, ir
from rb.compiler import Compiler, compile_program
from rb.dispatch import bundle
from rb.language import Program
from rb.profile import analyze
from test_limb_division import (LiteSVM, MASK, METER, PRESS, SIGNED, TOP, execute,
                                meter_cases, press_cases, word)
from tools.check_bundle import check_bundle


ROOT = Path(__file__).resolve().parents[1]
FLAGS = dict(typed_ranges=True, register_alloc=True, compact_math=True,
             word_proofs=True, compact_ratios=True, wide_ratio=True)


def images(source, **options):
    blob = ir.encode(source)
    flags = dict(FLAGS, **options)
    with patch.object(division, "_compact_full", return_value=False):
        old = compile_program(blob, **flags)[0]
    return old, compile_program(blob, **flags)[0]


def cases():
    yield from meter_cases()
    yield from press_cases()
    # A low-word borrow at quotient one, and both sides of the strict
    # upper-word comparison at each possible byte boundary.
    yield 3 << 64, (2 << 64) + MASK
    for bits in (1, 8, 16, 24, 32, 40, 48, 56):
        for upper in (1, 253):
            for change in (-1, 0, 1):
                h = (upper << bits) + change
                for low in (0, MASK):
                    yield (h << 64) + low, (upper << 64) + MASK
    rng = Random(20415)
    for width in range(65, 129):
        yield rng.getrandbits(128), rng.getrandbits(width) | (1 << (width-1))


class FullWidth(unittest.TestCase):
    def test_explicit_profile_only(self):
        for flag in ("wide_ratio", "compact_ratios", "compact_math"):
            old, new = images(METER, **{flag: False})
            self.assertEqual(old, new)
        self.assertEqual(*images(PRESS))  # proven word divisor
        c = Compiler(Program(ir.encode(METER)))
        for option, value in FLAGS.items():
            setattr(c, option, value)
        old, new = images(METER)
        self.assertEqual(c.build()[0], new)
        self.assertLess(len(new), len(old))
        # Two scalar digits, seven leading bytes, up to 64 bit steps.
        self.assertEqual(sorted(c.repeat_bounds.values()), [1, 1, 6, 6, 6, 63, 63, 63])
        self.assertGreater(analyze(c)["max_instructions"], 0)

    def test_linked_dynamic_store(self):
        src = METER.replace("input energy", "input tag:u8 energy").replace(
            "owned epoch", "owned prefix epoch").replace(
                "require stamp != 99", "store64(tail(meter),0,stamp)\nrequire stamp != 99")
        routes = [(4, src)]
        image = bundle(routes, decode_first=True, **FLAGS)
        report = check_bundle(routes, image, reads=True, decode_first=True, **FLAGS)
        self.assertEqual(sha256(image).hexdigest(), report["elf_sha256"])
        self.assertEqual(len(report["handlers"][0]["sites"]), 1)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_divmod_priority_and_rollback(self):
        pair = images(METER)
        before = bytes(range(40))
        c = Compiler(Program(ir.encode(METER)))
        for option, value in FLAGS.items():
            setattr(c, option, value)
        self.assertEqual(c.build()[0], pair[1])
        bound = analyze(c)["max_instructions"]
        values = [(n, d, 7) for n, d in dict.fromkeys(cases())]
        values.extend([(TOP, 0, 0), (TOP, 0, 99), (TOP, TOP, 99),
                       (TOP, 1 << 64, 99), (TOP, 1 << 110, 99)])
        for n, d, stamp in values:
            with self.subTest(n=n, d=d, stamp=stamp):
                data = word(n) + word(d) + pack("<Q", stamp)
                (old, base), (new, cu) = [execute(img, data, before) for img in pair]
                self.assertEqual(old, new)
                self.assertLessEqual(cu, bound)
                self.assertLessEqual(cu, base)
                code = 710 if not stamp else 11 if not d else 711 if stamp == 99 else None
                if code:
                    self.assertIn(f"Custom({code})", new[0])
                    self.assertEqual(new[1], before)
                else:
                    q, r = divmod(n, d)
                    self.assertEqual(new[:2], (None, pack("<Q", stamp)+word(q)+word(r)))
                    if d > MASK and n >= d:
                        self.assertLess(cu, base)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_signed_magnitudes(self):
        pair = images(SIGNED)
        minimum = -(1 << 127)
        for n in (minimum, -15, 0, 1, -minimum-1):
            for d in (minimum, -(1 << 65), -1, 0, 1, MASK, 1 << 64, -minimum-1):
                data = word(n) + word(d)
                (old, base), (new, cu) = [execute(img, data, bytes(32)) for img in pair]
                self.assertEqual(old, new)
                self.assertLessEqual(cu, base)
                if not d or (n, d) == (minimum, -1):
                    self.assertIn("Custom(11)", new[0])
                else:
                    q = abs(n)//abs(d) * (-1 if (n < 0) != (d < 0) else 1)
                    self.assertEqual(new[:2], (None, word(q)+word(n-q*d)))

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_independent_models(self):
        from scale.matrix import advanced
        from scale.matrix.run import measure_pair
        models = [m for m in advanced.programs() if m.number in (44, 46, 47)]
        self.assertEqual({m.number for m in models}, {44, 46, 47})
        for model in models:
            src = (ROOT / model.path).read_bytes()
            pair = images(src.decode("utf8"))
            row = measure_pair(model, src, pair, {})
            self.assertLess(len(pair[1]), len(pair[0]))
            saved = [c["base_cu"]-c["test_cu"] for c in row["cases"]]
            self.assertGreaterEqual(min(saved), 0)
            self.assertGreater(sum(saved), 0)
