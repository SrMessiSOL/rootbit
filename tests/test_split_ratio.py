"""Isolate the checked ratio helper from caller-side range simplifications."""
from importlib.util import find_spec
from pathlib import Path
from random import Random
from struct import pack
import unittest
from unittest.mock import patch

from rb import ir, ratio
from rb.compiler import compile_program
from tests.test_compact_ratios import M, PROFILE, SOURCE

ROOT = Path(__file__).resolve().parents[1]
OPTIONS = dict(PROFILE, compact_ratios=True, word_proofs=True,
               path_bounds=True, bounded_ratios=True)


def builds(source, **flags):
    blob = ir.encode(source)
    options = dict(OPTIONS, **flags)
    with patch.object(ratio, "_split_digits", return_value=False):
        original = compile_program(blob, **options)[0]
    return original, compile_program(blob, **options)[0]


def cases():
    b = 1 << 32
    yield from [(0, M, 0), (0, M, 1), (1, M, 1), (M, 1, 2), (M, M, M-1),
                (M, M, M), (M, 2, 2), (M, 3, 2), (M, 5, 0), (M-1, M-1, M-1)]
    for d in [2, 3, 7, b-1, b, b+1, 2**63-1, 2**63, 2**63+1, M-1, M]:
        yield from [(M, d, d), (M, d-1, d), (M, min(d+1, M), d),
                    (1 << (d.bit_length()//2), 1 << 61, d)]
    rng = Random(31049)
    for _ in range(60):
        yield rng.getrandbits(64), rng.getrandbits(64), rng.getrandbits(64)


class SplitRatio(unittest.TestCase):
    def test_both_options_required(self):
        src = SOURCE.format(adjust="")
        for missing in ("bounded_ratios", "compact_ratios"):
            self.assertEqual(*builds(src, **{missing: False}))

    @unittest.skipUnless(find_spec("solders"), "signed LiteSVM required")
    def test_words_rounding_overflow_and_rollback(self):
        from tests.test_compact_families import execute
        for adjust, bias in (("", lambda d: 0), (" + (u128(divisor) - 1)", lambda d: d-1),
                             (" - 1", lambda d: -1)):
            old, new = builds(SOURCE.format(adjust=adjust))
            self.assertLess(len(new), len(old))
            savings = set()
            for i, (x, y, d) in enumerate(cases()):
                ok = int(i % 5 != 1)
                n = x*y + bias(d)
                invalid = not d or n < 0 or n//d > M
                error = 11 if invalid else None if ok else 711
                initial = pack("<Q", 17)
                data = pack("<QQQB", x, y, d, ok)
                before, base = execute(old, data, initial)
                after, cu = execute(new, data, initial)
                self.assertEqual(before, after)
                self.assertLessEqual(cu, base)
                savings.add(base-cu)
                if error:
                    self.assertIn(f"Custom({error})", after[0])
                    self.assertEqual(after[1], initial)
                else:
                    self.assertEqual(after[:2], (None, pack("<Q", n//d)))
            self.assertTrue({0, 1, 2} <= savings)

    @unittest.skipUnless(find_spec("solders"), "signed LiteSVM required")
    def test_independent_models(self):
        from scale.matrix import medium, advanced
        from scale.matrix.run import measure_pair
        models = [p for p in (*medium.programs(), *advanced.programs()) if p.number in (28, 43, 46)]
        self.assertEqual({p.number for p in models}, {28, 43, 46})
        for model in models:
            src = (ROOT / model.path).read_bytes()
            for floor_only in (False, True):
                images = builds(src.decode("utf8"), wide_ratio=floor_only)
                row = measure_pair(model, src, images, {})
                savings = [c["base_cu"]-c["test_cu"] for c in row["cases"]]
                self.assertLess(len(images[1]), len(images[0]))
                self.assertGreaterEqual(min(savings), 0)
                self.assertGreater(max(savings), 0)
