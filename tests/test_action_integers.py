import itertools
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest

from experiments.contracts.integers import TYPES


def vectors():
    rng = random.Random(712)
    for kind, t in TYPES.items():
        lo, hi = t.limits
        edge = {lo, lo+1, 0, 1, 2, 3, 7, hi-1, hi}
        if t.signed:
            edge.update([-1, -2, -3, -7])
        for target, u in TYPES.items():
            bounds = {v+d for v in u.limits for d in (-1, 0, 1)}
            for a in sorted(edge | {x for x in bounds if lo <= x <= hi}):
                yield kind, target, a, 0
        for a in sorted(edge):
            yield kind, "neg", a, 0
        pairs = itertools.product(sorted(edge), repeat=2)
        random_pairs = ((rng.randint(lo, hi), rng.randint(lo, hi)) for _ in range(128))
        for a, b in itertools.chain(pairs, random_pairs):
            for op in ("add", "sub", "mul", "div", "rem", "cmp"):
                yield kind, op, a, b


def outcome(kind, op, a, b):
    t = TYPES[kind]
    try:
        if op in TYPES:
            return str(t.cast(a, op))
        return str(t.eval(op, a, None if op == "neg" else b))
    except OverflowError:
        return "overflow"
    except ZeroDivisionError:
        return "zero"


class Integers(unittest.TestCase):
    def test_domain(self):
        for t in TYPES.values():
            lo, hi = t.limits
            for value in (lo-1, hi+1):
                with self.assertRaises(OverflowError):
                    t.eval("mul", value, 0)
            with self.assertRaises(TypeError):
                t.eval("add", True, 0)
            if t.signed:
                self.assertEqual(t.eval("div", -7, 3), -2)
                self.assertEqual(t.eval("rem", -7, 3), -1)
                for op in ("div", "rem"):
                    with self.assertRaises(OverflowError):
                        t.eval(op, lo, -1)

    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_checked_rust(self):
        rows = list(vectors())
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "oracle.exe"
            subprocess.run(["rustc", "--edition=2021", "experiments/contracts/oracle.rs", "-o", exe], check=True)
            data = "".join("%s %s %s %s\n" % row for row in rows)
            actual = subprocess.check_output([exe], input=data, text=True).splitlines()
        self.assertEqual(len(rows), len(actual))
        for row, rust in zip(rows, actual):
            self.assertEqual(outcome(*row), rust, row)
