"""CLI behavior and negative controls for data-only VM projects."""
import json
from importlib.util import find_spec
from pathlib import Path
import subprocess
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class ProjectBank(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="preview bank ")
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)

    def cli(self, cwd, *args, error=None):
        result = subprocess.run([sys.executable, "-B", ROOT / "rootbit.py", *args],
                                cwd=cwd, text=True, capture_output=True, timeout=40)
        self.assertNotIn("Traceback", result.stderr, result.stderr)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            self.assertNotIn("transactions passed", result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_token_projects(self):
        for name in ("vault", "escrow", "repay", "swap", "stake", "fill"):
            with self.subTest(name=name):
                project = self.base / ("demo_" + name)
                self.cli(self.base, "template", name, project)
                report = self.cli(project, "test")
                self.assertIn("signed transactions passed", report)
                self.assertIn("rollback", report)
                self.assertIn("profile experimental", report)
                self.assertFalse((project / "build").exists())

    def test_mapped_bundle_runs_the_same_error_policy_as_the_build(self):
        project = self.base / "vault"
        shutil.copytree(ROOT / "examples/custody/vault", project)
        manifest = project / "Rootbit.bundle.json"
        spec = json.loads(manifest.read_bytes())
        spec["errors"] = {"signer.maker": 3010, "pda.state": 2006, "accounts": 3005}
        manifest.write_text(json.dumps(spec))
        path = project / "tests/litesvm.json"
        fixtures = json.loads(path.read_bytes())
        call = fixtures["transactions"][0]["calls"][0]
        fixtures["transactions"].insert(0, dict(name="missing maker", calls=[dict(call, unsigned=["maker"])],
                                                 expect={}, error=[0, 3010]))
        path.write_text(json.dumps(fixtures))
        self.cli(project, "bundle")
        report = self.cli(project, "test")
        self.assertIn("6 signed transactions passed", report)
        build = json.loads((project / "build/manifest.json").read_bytes())
        self.assertIn(build["elf_sha256"], report)
        self.assertEqual(build["errors"], spec["errors"])
        del spec["errors"]
        manifest.write_text(json.dumps(spec))
        self.cli(project, "test", error="instruction 0 (open)")

    def test_replay_prefix_and_account_diagnostics(self):
        self.cli(self.base, "template", "vault", "one")
        project = self.base / "one"
        path = project / "tests/litesvm.json"
        fixtures = json.loads(path.read_bytes())
        fixtures["transactions"][2]["expect"]["custody"] = 1
        path.write_text(json.dumps(fixtures))
        report = self.cli(project, "test", "--through", "2")
        self.assertIn("Partial run | transactions 1 through 2 of 4", report)
        self.assertIn("rollback after deposit", report)
        self.assertNotIn("PASS withdraw", report)
        for message in ("transaction 3 ('deposit')", "SPL amount expected 1, got 10",
                        "Replay: rootbit test --vm litesvm --through 3"):
            self.cli(project, "test", "--vm", "litesvm", "--through", "3", error=message)
        fixtures["transactions"][2]["calls"][0]["args"]["typo"] = 2
        path.write_text(json.dumps(fixtures))
        self.cli(project, "test", error="instruction 0: main arguments")
        self.cli(project, "test", "--through", "0", error="must be between 1 and 4")
        self.cli(project, "test", "--through", "5", error="must be between 1 and 4")

    def test_disagrees_with_incorrect_expectations(self):
        self.cli(self.base, "template", "vault", "one")
        project = self.base / "one"
        path = project / "tests/litesvm.json"
        original = path.read_bytes()
        for step, edit, message in (
            (0, {"error": [0, 13]}, "expected"),
            (1, {"error": [0, 13]}, "expected"),
            (1, {"expect": {"custody": 1}}, "must roll back"),
            (2, {"cpi": []}, "CPI target mismatch"),
            (2, {"expect": {"custody": 1}}, "unexpected committed account"),
            (2, {"calls": [{"args": {"tag": 1, "amount": -1}}]}, "expected u64"),
            (2, {"unexpected": 3}, "expected"),
        ):
            with self.subTest(step=step, change=edit):
                spec = json.loads(original)
                spec["transactions"][step].update(edit)
                path.write_text(json.dumps(spec))
                self.cli(project, "test", "--vm", "litesvm", error=message)
        path.write_bytes(b'{"keys": [], "keys": []}')
        self.cli(project, "test", error="duplicate JSON key")
        self.cli(project, "test", "src/main.root", "tests/litesvm.json",
                 "--vm", "litesvm", error="without positional paths")

    def test_bundles_from_sources(self):
        for folder in ("examples/custody/vault", "examples/airdrop"):
            with self.subTest(folder=folder):
                result = self.cli(ROOT / folder, "test", "--vm", "litesvm")
                self.assertIn("5 signed transactions passed", result)
                self.assertIn("2 CPI", result)
                print(folder, result)
