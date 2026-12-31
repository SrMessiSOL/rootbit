"""Exercise the same installed project interface on an unrelated repair shop."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from rb.bundle_cli import load_project, PROJECT
from tests.test_dispatch_envelope import SET, FINISH


class PreviewBundle(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="rootbit project ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = self.root / PROJECT
        self.build = self.root / "build"
        self.rows = [dict(name="setQuota", tag=12, source="change.root"),
                     dict(name="finish", tag=11, source="finish.root")]
        for row, src in zip(self.rows, [SET, FINISH]):
            (self.root / row["source"]).write_text(src, encoding="utf-8")
        self.spec()

    def spec(self, profile="experimental", rows=None):
        self.config.write_text(json.dumps(dict(profile=profile, handlers=self.rows if rows is None else rows)))

    def cli(self, *args, ok=True):
        cli = Path(__file__).resolve().parents[1] / "rootbit.py"
        proc = subprocess.run([sys.executable, "-B", cli, "bundle", *args], cwd=self.root,
                              text=True, capture_output=True, timeout=45)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr + proc.stdout)
        self.assertNotIn("Traceback", proc.stderr)
        return proc

    def test_matches_explicit_and_is_repeatable(self):
        self.cli("--check", ok=False)
        self.assertFalse(self.build.exists())
        self.cli()
        self.cli("11=finish.root", "12=change.root", "--profile", "experimental", "-o", "original")
        original = self.root / "original"
        self.assertEqual({p.name for p in self.build.iterdir()}, {p.name for p in original.iterdir()} | {"index.ts"})
        for path in original.iterdir():
            self.assertEqual(path.read_bytes(), (self.build / path.name).read_bytes())
        index = (self.build / "index.ts").read_text()
        self.assertIn("finish(programId:", index)
        self.assertIn("setQuota(programId:", index)
        self.assertIn('route11.instruction(programId, accounts, { ...args, "tag": 11 })', index)
        self.spec(rows=list(reversed(self.rows)))
        self.cli("--check")
        self.cli()

    def test_validation_policy_has_one_meaning_across_cli_modes(self):
        policy = {"accounts": 3005, "signer.tech": 3010, "mut.shop": 2000}
        mapping = self.root / "errors.json"
        mapping.write_text(json.dumps(policy))
        self.cli("-o", "native")
        spec = json.loads(self.config.read_bytes())
        self.config.write_text(json.dumps(dict(spec, errors=policy)))
        self.cli()
        self.cli("--check")
        self.cli("11=finish.root", "12=change.root", "--profile", "experimental",
                 "--error-map", "errors.json", "--against", "build/program.so")
        self.cli("--error-map", "errors.json", ok=False)
        manifest = json.loads((self.build / "manifest.json").read_bytes())
        native = json.loads((self.root / "native/manifest.json").read_bytes())
        self.assertEqual(manifest["errors"], policy)
        self.assertNotIn("errors", native)
        for field in ("handlers", "profile", "options"):
            self.assertEqual(manifest[field], native[field])
        self.assertNotEqual(manifest["elf_sha256"], native["elf_sha256"])
        self.config.write_text(json.dumps(spec))
        self.cli("--check", ok=False)
        mapping.write_text('{"accounts":3005,"accounts":2}')
        self.assertIn("duplicate JSON", self.cli("11=finish.root", "--profile", "experimental",
                      "--error-map", "errors.json", "-o", "bad", ok=False).stderr)

    def test_invalid_and_unused_error_maps(self):
        spec = json.loads(self.config.read_bytes())
        for errors in (None, [], {}, {"accounts": 0}, {"accounts": True}, {"accounts": 2**31},
                       {"signer.nobody": 3}, {"pda.shop": 4}, {"mut.tech": 7}, {"custom.3": 8},
                       {"signer.tech": "3010"}, {"instruction": -1}, {"unknown": 1}):
            with self.subTest(errors=errors):
                self.config.write_text(json.dumps(dict(spec, errors=errors)))
                self.cli(ok=False)
                self.assertFalse(self.build.exists())

    def test_stale_builds_are_preserved(self):
        self.cli()
        for name in ["program.so", "manifest.json", "index.ts", "12.ts", "11.idl"]:
            path = self.build / name
            before = path.read_bytes()
            path.write_bytes(before + b"!")
            self.assertIn(name, self.cli("--check", ok=False).stderr)
            self.assertEqual(path.read_bytes(), before + b"!")
            path.write_bytes(before)
        self.rows[0]["name"] = "change"
        self.spec()
        self.assertIn("index.ts", self.cli(ok=False).stderr)
        self.cli("-o", "next")
        self.cli("--check", "next")
        self.assertIn("setQuota(", (self.build / "index.ts").read_text())

    def test_map_rejects_bad_inputs_before_writing(self):
        for fault in (dict(tag=True), dict(tag=11), dict(tag=256), dict(name="finish"),
                      dict(name="quoted'"), dict(name="__proto__"), dict(source="../file.root"),
                      dict(source="C:/invalid.root"), dict(source="a.txt"), dict(unknown=True)):
            self.spec(rows=[dict(self.rows[0], **fault), self.rows[1]])
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                load_project(self.root)
        self.spec(profile="production")
        self.cli(ok=False)
        self.config.write_text('{"profile":"a","profile":"experimental","handlers":[]}')
        with self.assertRaisesRegex(ValueError, "duplicate JSON"):
            load_project(self.root)
        self.assertFalse(self.build.exists())

    def test_explicit_arguments_keep_requiring_profile_and_target(self):
        self.cli("11=finish.root", "-o", "other", ok=False)
        self.cli("11=finish.root", "--profile", "experimental", ok=False)
        self.assertFalse((self.root / "other").exists())
        self.assertFalse(self.build.exists())
