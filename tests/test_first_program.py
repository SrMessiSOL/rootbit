"""Exercise project discovery, explicit CLI compatibility and an exact image."""
from hashlib import sha256
from importlib.util import find_spec
import json
import os
import subprocess
import sys
from pathlib import Path
from struct import pack
import tempfile
import unittest



class FirstProgram(unittest.TestCase):
    # Mirror the installed/zipapp command used by test_templates. Never depend
    # on cwd, PYTHONPATH or a pre-existing build inside the repository.
    def setUp(self):
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        self.env = env
        exe = env.get("ROOTBIT_TEMPLATE_CLI")
        self.cli = ([str(Path(exe).resolve())] if exe else
                    [sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "rootbit.py")])
        temp = tempfile.TemporaryDirectory(prefix="rootbit first ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.demo = self.base / "demo"

    def run_cli(self, *args, project=True, ok=True):
        proc = subprocess.run([*self.cli, *args], cwd=self.demo if project else self.base,
                              env=self.env, capture_output=True, text=True)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr + proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        return proc

    def scaffold(self):
        self.run_cli("template", "counter", "demo", project=False)

    def test_counter_and_explicit_json_lines(self):
        self.scaffold()
        summary = self.run_cli("test").stdout.splitlines()
        self.assertIn("profile experimental", summary[0])
        self.assertEqual(summary[1], "PASS increment | accepted | amount=1 | state.value 41 -> 42")
        for row, name, status in zip(summary[2:5], ["zero amount", "missing signature", "overflow"],
                                     [13, 3, 11], strict=True):
            self.assertIn(f"PASS {name} | rejected (status {status})", row)
        self.assertEqual(summary[-1], "4 cases passed")
        for flags in [[], ["--profile", "experimental"]]:
            proc = self.run_cli("test", "src/main.root", "tests/cases.json", *flags)
            cases = [json.loads(line) for line in proc.stdout.splitlines()]
            self.assertEqual([r["case"] for r in cases], list(range(4)))
            self.assertEqual([r["status"] for r in cases], [0, 13, 3, 11])
            self.assertEqual([r["state"]["state.value"] for r in cases], [42, 41, 41, 2**64-1])

    def test_prefix_and_reproduction_command(self):
        self.scaffold()
        cases = self.demo / "tests/cases.json"
        spec = json.loads(cases.read_bytes())
        spec[2]["status"] = 0
        cases.write_text(json.dumps(spec))
        report = self.run_cli("test", "--through", "2").stdout
        self.assertIn("Partial run | cases 1 through 2 of 4", report)
        self.assertNotIn("missing signature", report)
        failed = self.run_cli("test", "--through", "3", ok=False)
        self.assertIn("missing signature", failed.stderr)
        self.assertIn("Replay: rootbit test --through 3", failed.stderr)
        self.assertIn("must be between 1 and 4", self.run_cli("test", "--through", "0", ok=False).stderr)
        self.run_cli("test", "src/main.root", "tests/cases.json", "--through", "1", ok=False)

    def test_generic_project(self):
        self.run_cli("new", "demo", project=False)
        summary = self.run_cli("test").stdout
        self.assertIn("amount=21 | state.value 41 -> 42", summary)
        self.assertIn("1 case passed", summary)
        self.assertFalse((self.demo / "counter.promise").exists())

    def test_missing_paths_and_invalid_expectation(self):
        self.assertIn("Rootbit.json", self.run_cli("test", project=False, ok=False).stderr)
        self.scaffold()
        self.assertIn("both SOURCE and CASES", self.run_cli("test", "src/main.root", ok=False).stderr)
        path = self.demo / "tests/cases.json"
        cases = json.loads(path.read_text())
        cases[0]["expect"]["state.value"] = 43
        path.write_text(json.dumps(cases))
        failed = self.run_cli("test", ok=False)
        self.assertIn("case 1 failed", failed.stderr)
        self.assertIn("wrong state state.value, expected 43, got 42", failed.stderr)
        self.assertNotIn("cases passed", failed.stdout)
        path.unlink()
        self.assertIn("tests/cases.json", self.run_cli("test", ok=False).stderr)

    def test_token_project_points_to_vm(self):
        self.run_cli("template", "escrow", "demo", project=False)
        self.assertTrue((self.demo / "tests/litesvm.json").is_file())
        self.assertIn("LiteSVM", (self.demo / "tests/README.md").read_text())
        if find_spec("solders"):
            self.assertIn("4 signed transactions passed", self.run_cli("test").stdout)
        else:
            error = self.run_cli("test", ok=False).stderr
            self.assertIn("LiteSVM", error)
            self.assertIn("solders", error)

    @unittest.skipUnless(find_spec("z3"), "requires the verification extra")
    def test_counter_promise_and_two_negative_controls(self):
        self.scaffold()
        self.run_cli("build", "--profile", "experimental")
        image = self.demo / "build/main.so"
        args = ["certify", "counter.promise", "--profile", "experimental", "--against", "build/main.so"]
        proof = json.loads(self.run_cli(*args).stdout)
        self.assertEqual(proof["status"], "proved")
        self.assertEqual(proof["profile"], "experimental")
        self.assertEqual(proof["claims"], dict.fromkeys(("OnlyIf", "Works", "Effect"), "proved"))
        self.assertEqual(proof["elf_sha256"], sha256(image.read_bytes()).hexdigest())

        contract = self.demo / "counter.promise"
        original = contract.read_text()
        contract.write_text(original.replace("set state.value = state.value + amount",
                                             "set state.value = state.value"))
        wrong = json.loads(self.run_cli(*args, ok=False).stdout)
        self.assertEqual(wrong["status"], "refuted")
        self.assertEqual(wrong["claims"]["Effect"], "refuted")
        contract.write_text(original)
        data = bytearray(image.read_bytes())
        data[-1] ^= 1
        image.write_bytes(data)
        changed = json.loads(self.run_cli(*args, ok=False).stdout)
        self.assertEqual(changed["status"], "inconclusive")
        self.assertIn("ELF differs", changed["reason"])

    @unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
    def test_signed_counter_on_the_profile_image(self):
        from test_compact_families import execute
        self.scaffold()
        self.run_cli("build", "--profile", "experimental")
        image = (self.demo / "build/main.so").read_bytes()
        for before, amount, code in [(41, 1, 0), (41, 0, 13), (2**64 - 1, 1, 11)]:
            with self.subTest(before=before, amount=amount):
                (error, state, _, _), _ = execute(image, pack("<Q", amount), pack("<Q", before))
                self.assertEqual(state, pack("<Q", before if code else before + amount))
                if code:
                    self.assertIn(f"Custom({code})", error)
                else:
                    self.assertIsNone(error)
