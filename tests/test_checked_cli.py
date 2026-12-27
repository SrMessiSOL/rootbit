"""The public checked build must reproduce the Python API exactly."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from importlib.util import find_spec

from rb import ir
from rb.compiler import compile_program
from scale.collections.powers import source


ROOT = Path(__file__).resolve().parents[1]
FLAG = "--optimize-checked"
PROFILE = dict(typed_ranges=True, register_alloc=True, compact_math=True)


class CheckedCLI(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.src = self.work / "sample.root"
        self.out = self.work / "output.so"
        self.src.write_text(source(4096, 4, 4, 1), encoding="utf-8")

    def cli(self, *args, error=None):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "rootbit.py"), *args],
                                cwd=self.work, capture_output=True, text=True)
        if error:
            self.assertNotEqual(result.returncode, 0)
            if args[0] == "verify":
                report = json.loads(result.stdout)
                self.assertEqual(report["status"], "inconclusive")
                self.assertIn(error, report["reason"])
            else:
                self.assertIn(error, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_catalog_build_ir_and_budget(self):
        blob = ir.encode(self.src.read_text())
        default = compile_program(blob)[0]
        image, listing = compile_program(blob, **PROFILE)
        self.assertLess(len(image), len(default))
        self.cli(self.src, "-o", self.out)
        self.assertEqual(self.out.read_bytes(), default)
        self.cli("build", FLAG, self.src, "--budget-bytes", str(len(image)), "-o", self.out)
        self.assertEqual(self.out.read_bytes(), image)
        self.cli("check", FLAG, self.src)
        packed = self.src.with_suffix(".rbb")
        self.cli(self.src, "--emit", "rbb", "-o", packed)
        self.assertEqual(packed.read_bytes(), blob)
        self.cli(FLAG, packed, "-o", self.out)
        self.assertEqual(self.out.read_bytes(), image)
        self.cli(FLAG, packed, "--emit", "asm", "-o", self.out)
        self.assertEqual(self.out.read_bytes(), listing.encode())
        self.cli(FLAG, packed, "--emit", "json", "-o", self.out)
        report = json.loads(self.out.read_bytes())
        self.assertEqual(report["elf_bytes"], len(image))
        self.cli(FLAG, self.src, "--budget-cu", str(report["max_instructions"]), "-o", self.out)
        self.assertEqual(self.out.read_bytes(), image)
        self.out.write_bytes(b"previous")
        self.cli(FLAG, self.src, "--budget-bytes", str(len(image)-1), "-o", self.out,
                 error="ELF size")
        self.cli(FLAG, self.src, "--budget-cu", str(report["max_instructions"]-1),
                 "-o", self.out, error="exceed")
        self.assertEqual(self.out.read_bytes(), b"previous")

    @unittest.skipUnless(find_spec("solders"), "finance fixtures require solders")
    def test_finance_matches_measured_build(self):
        from scale.matrix.equivalence import COMPARE, typed_source
        text = typed_source((COMPARE / "full.root").read_text(encoding="utf-8"))
        self.src.write_text(text, encoding="utf-8")
        self.cli(FLAG, self.src, "-o", self.out)
        self.assertEqual(self.out.read_bytes(), compile_program(ir.encode(text), **PROFILE)[0])

    def test_conflicts_and_unchecked_sources_preserve_output(self):
        self.out.write_bytes(b"previous")
        for option in ("--range-opt", "--no-opt", "--compact-errors", "--no-short-power",
                       "--no-fast-returns", "--no-specialize"):
            self.cli(FLAG, option, self.src, "-o", self.out, error="conflicts")
        self.src.write_text("program legacy\ninput tag:u8\naccept\n")
        self.cli(FLAG, self.src, "-o", self.out, error="requires checked integers")
        self.cli("verify", FLAG, self.src, "-o", self.out, error="requires compilation")
        self.assertEqual(self.out.read_bytes(), b"previous")
