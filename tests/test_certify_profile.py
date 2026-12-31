"""Standalone certificate identity, controls and policy isolation."""
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROMISE = ROOT / "scale/promises/counter.promise"
SOURCE = ROOT / "scale/matrix/simple/counter.root"
PROFILE = ("--profile", "experimental")


@unittest.skipUnless(find_spec("z3"), "requires z3-solver")
class CertifyProfile(unittest.TestCase):
    def cli(self, *args, code=0):
        result = subprocess.run([sys.executable, "-B", ROOT / "rootbit.py", *args],
                                cwd=ROOT, capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout

    def test_exact_image_and_manifest(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            binary, info, proven = folder / "cli.so", folder / "cli.json", folder / "proof.so"
            self.cli(SOURCE, *PROFILE, "-o", binary)
            self.cli(SOURCE, *PROFILE, "--emit", "json", "-o", info)
            report = json.loads(self.cli("certify", PROMISE, *PROFILE, "--against", binary))
            self.assertEqual(report["build_manifest"], json.loads(info.read_text())["build_manifest"])
            self.assertEqual(report["elf_sha256"], sha256(binary.read_bytes()).hexdigest())
            self.assertEqual(report["claims"], dict(OnlyIf="proved", Works="proved", Effect="proved"))
            self.assertEqual(report["image_kind"], "standalone_profile_elf")
            self.assertEqual(report["entry_pc"], 0)
            self.assertEqual(report, json.loads(self.cli("certify", PROMISE, *PROFILE, "-o", proven)))
            self.assertEqual(binary.read_bytes(), proven.read_bytes())

            original = proven.read_bytes()
            binary.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
            mismatch = json.loads(self.cli("certify", PROMISE, *PROFILE, "--against", binary, code=1))
            self.assertEqual(mismatch["status"], "inconclusive")
            self.assertIn("ELF differs", mismatch["reason"])
            self.assertNotIn("claims", mismatch)

    def test_conflicting_flags_are_not_ignored(self):
        for options in (("--compact",), ("--back-edge-limit", "0"), ("--linked-selector", "0")):
            with self.subTest(options=options):
                response = self.cli("certify", PROMISE, *PROFILE, *options, "--against", "absent.so", code=1)
                report = json.loads(response)
                self.assertEqual(report["status"], "inconclusive")
                self.assertIn("--profile conflicts", report["reason"])

    def test_wrong_effect_never_writes_elf(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / SOURCE.name
            contract = Path(directory) / PROMISE.name
            image = source.with_suffix(".so")
            source.write_bytes(SOURCE.read_bytes())
            text = PROMISE.read_text().replace("../matrix/simple/", "")
            contract.write_text(text.replace("set state.count = state.count + step", "set state.count = step"))
            report = json.loads(self.cli("certify", contract, *PROFILE, "-o", image, code=1))
            self.assertEqual(report["status"], "refuted")
            self.assertEqual(report["claims"], dict(OnlyIf="proved", Works="proved", Effect="refuted"))
            self.assertIn("Effect", report["counterexamples"])
            self.assertFalse(image.exists())

    def test_default_report_retains_original_policy(self):
        report = json.loads(self.cli("certify", PROMISE))
        self.assertEqual(report["status"], "proved")
        self.assertEqual(report["profile"], dict(compact_math=True, register_alloc=True,
                                                 typed_ranges=True, word_proofs=True,
                                                 compact_predicates=False))
        self.assertNotIn("build_manifest", report)
