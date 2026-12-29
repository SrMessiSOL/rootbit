"""A low digit is an unsigned 32-bit value, including when bit 31 is set."""
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
import random
from struct import pack
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from rb import ir
from rb.compiler import compile_program

ROOT = Path(__file__).resolve().parents[1]
PROFILE = dict(typed_ranges=True, register_alloc=True, compact_math=True)
M = (1 << 64) - 1
SOURCE = """program metered
checked integers
input x:u64 y:u64 divisor:u64 confirm:u8
account ledger signer mut owned value:u64
ledger.value = 1
ledger.value = u64((u128(x) * u128(y){adjust}) / u128(divisor))
require confirm == 1 else 711
accept
"""


class CompactRatios(unittest.TestCase):
    def test_profile_is_explicit(self):
        src = SOURCE.format(adjust="")
        blob = ir.encode(src)
        for opts in ({}, dict(typed_ranges=True, optimize=False)):
            with self.assertRaisesRegex(ValueError, "compact ratios"):
                compile_program(blob, compact_ratios=True, **opts)
        with self.assertRaisesRegex(ValueError, "compact ratios"):
            compile_program(blob, compact_ratios=1, **PROFILE)
        with TemporaryDirectory() as work:
            path = Path(work) / "meter.root"
            path.write_text(src)
            out = path.with_suffix(".so")
            cmd = [sys.executable, "-B", str(ROOT/"rootbit.py"), str(path), "--compact-ratios"]
            result = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--compact-ratios requires", result.stderr)
            subprocess.run(cmd + ["--optimize-checked"], cwd=work, check=True, capture_output=True)
            self.assertEqual(out.read_bytes(), compile_program(blob, compact_ratios=True, **PROFILE)[0])

    def test_linked_checked_image(self):
        from rb.dispatch import bundle
        from rb.checks.check_bundle import check_bundle
        src = SOURCE.format(adjust="").replace("input x:", "input tag:u8 x:")
        routes = [(4, src)]
        control = bundle(routes, **PROFILE)
        options = dict(PROFILE, compact_ratios=True)
        image = bundle(routes, **options)
        self.assertLess(len(image), len(control))
        checked = check_bundle(routes, image, direct_fields=True, **options)
        self.assertEqual(checked["elf_sha256"], sha256(image).hexdigest())
        with self.assertRaises(ValueError):
            check_bundle(routes, control, direct_fields=True, **options)

    @unittest.skipUnless(find_spec("solders"), "signed LiteSVM required")
    def test_rounding_overflow_and_rollback(self):
        from tests.test_compact_families import execute
        rng = random.Random(4817)
        edges = [0, 1, (1 << 31) - 1, 1 << 31, (1 << 32) - 1, 1 << 32,
                 (1 << 32) + 1, (1 << 63) - 1, 1 << 63, M-1, M]
        cases = [(x, M-x, d, 1) for x in edges for d in (0, 1, 1 << 32, M)]
        cases.extend([(M, M, M-1, 1), (M, M, M, 1), (M, 2, 2, 0),
                      (1 << 63, 2, 3, 1), (0, 0, 0, 0), (0, M, 1, 0)])
        cases.extend((rng.getrandbits(64), rng.getrandbits(64), rng.getrandbits(64), i % 3 != 0)
                     for i in range(40))
        for op, adjust in (("muldiv", ""), ("muldiv_up", " + (u128(divisor) - 1)"),
                           ("muldiv_strict", " - 1")):
            blob = ir.encode(SOURCE.format(adjust=adjust))
            old, new = [compile_program(blob, compact_ratios=flag, **PROFILE)[0] for flag in (False, True)]
            self.assertLess(len(new), len(old))
            for x, y, d, accepted in cases:
                product = x*y + {"muldiv": 0, "muldiv_up": d-1, "muldiv_strict": -1}[op]
                invalid = not d or product < 0 or product//d > M
                error = 11 if invalid else None if accepted else 711
                data, before = pack("<QQQB", x, y, d, accepted), pack("<Q", 17)
                control, cost = execute(old, data, before)
                result, cu = execute(new, data, before)
                self.assertEqual(control, result)
                self.assertLessEqual(cu, cost)
                if error:
                    self.assertIn(f"Custom({error})", result[0])
                    self.assertEqual(result[1], before)
                else:
                    self.assertEqual(result[:2], (None, pack("<Q", product//d)))


def independent():
    """Fail on larger images, changed effects, higher CU or loss of outside coverage."""
    from scale.matrix import simple, medium, advanced
    from scale.matrix.run import measure_pair
    rows = []
    for p in (*simple.programs(), *medium.programs(), *advanced.programs()):
        source = (ROOT / p.path).read_bytes()
        blob = ir.encode(source.decode("utf8"))
        pair = tuple(compile_program(blob, compact_ratios=m, word_proofs=True, **PROFILE)[0]
                     for m in (False, True))
        result = measure_pair(p, source, pair, {})
        saved = [x["base_cu"]-x["test_cu"] for x in result["cases"]]
        if min(saved) < 0 or len(pair[0]) < len(pair[1]):
            raise ValueError((p.number, "ratio profile regression"))
        rows.append((p.name, len(pair[0])-len(pair[1]), sum(saved), sum(v > 0 for v in saved)))
        print(p.number, *rows[-1], *(sha256(b).hexdigest() for b in pair))
    if len(rows) != 49 or sum(b > 0 and cu > 0 for _, b, cu, _ in rows) < 2:
        raise ValueError("need two independent size and compute improvements")


if __name__ == "__main__":
    independent()
