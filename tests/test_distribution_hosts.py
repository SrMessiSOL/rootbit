"""The Playground and its manifest must reproduce across host platforms."""

from pathlib import Path, PurePosixPath
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile


ROOT = Path(__file__).resolve().parents[1]


class Distribution(unittest.TestCase):
    def test_ordered_by_case_sensitive_components(self):
        rows = (ROOT / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        paths = [row.split("  ", 1)[1] for row in rows]
        self.assertEqual(paths, sorted(paths, key=PurePosixPath))

    def test_identical_zip_with_either_host_default(self):
        # Change the constructor's default, leaving explicit metadata to the packager.
        original = zipfile.ZipInfo.__init__

        def initialized(info, *args, **kwargs):
            original(info, *args, **kwargs)
            info.create_system = host

        expected = (ROOT / "docs/compiler.zip").read_bytes()
        script = ROOT / "tools/playground.py"
        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "compiler.zip"
            for host in (0, 3):
                with self.subTest(host=host), patch.object(zipfile.ZipInfo, "__init__", initialized), \
                        patch.object(sys, "argv", [str(script), "--output", str(dest)]):
                    runpy.run_path(str(script), run_name="__main__")
                    self.assertTrue(dest.read_bytes() == expected, "compiler.zip differs from signed tree")
