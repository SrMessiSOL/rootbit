"""Exercise scaffolds outside the checkout with the source, installed CLI or zipapp."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXE = os.environ.get("ROOTBIT_TEMPLATE_CLI")
CLI = [str(Path(EXE).resolve())] if EXE else [sys.executable, "-B", str(ROOT / "rootbit.py")]


class Templates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def cli(self, *args, cwd=None):
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        result = subprocess.run([*CLI, *args], cwd=cwd or self.base, env=env,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result.stdout

    def scaffold(self, name):
        folder = self.base / ("demo_" + name)
        output = self.cli("template", name, folder)
        self.assertEqual((folder / "src/main.root").read_bytes(),
                         (ROOT / "rb/templates" / (name + ".root")).read_bytes())
        return folder, output

    def cases(self, folder):
        output = self.cli("test", "src/main.root", "tests/cases.json", cwd=folder)
        return [json.loads(line) for line in output.splitlines()]

    def test_new(self):
        self.cli("new", "demo")
        rows = self.cases(self.base / "demo")
        self.assertEqual([(r["status"], r["state"]) for r in rows], [(0, {"state.value": 42})])

    def test_counter(self):
        folder, _ = self.scaffold("counter")
        rows = self.cases(folder)
        self.assertEqual([r["status"] for r in rows], [0, 13, 3, 11])
        self.assertEqual([r["state"]["state.value"] for r in rows], [42, 41, 41, 2**64 - 1])

    @unittest.skipUnless(find_spec("z3"), "transfer contracts require the verify extra")
    def test_transfer(self):
        folder, _ = self.scaffold("transfer")
        rows = self.cases(folder)
        self.assertEqual([r["status"] for r in rows], [0, 13, 13, 3])
        self.assertEqual([(r["state"]["source.balance"], r["state"]["destination.balance"])
                          for r in rows], [(5, 6), (9, 2), (9, 2**64 - 1), (9, 2)])

    def test_token_templates(self):
        for name in ("swap", "stake", "repay", "fill", "vault", "escrow"):
            with self.subTest(name=name):
                folder, output = self.scaffold(name)
                self.assertFalse((folder / "tests/cases.json").exists())
                self.assertIn("LiteSVM", output)
                self.assertIn("LiteSVM", (folder / "tests/README.md").read_text())
                self.cli("build", cwd=folder)
                self.cli("build", "--emit", "idl", cwd=folder)
                self.assertTrue((folder / "build/main.so").read_bytes().startswith(b"\x7fELF"))
                self.assertTrue(json.loads((folder / "build/main.idl").read_text())["pdas"])
