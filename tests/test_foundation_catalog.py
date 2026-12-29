"""Offline checks for discovery with no clone, toolchain or network."""
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scale.foundation.catalog import COMMIT, TREE, _discover, _tracked, catalog


LIB = '[package]\nname="sample-unit"\n[lib]\ncrate-type=["cdylib", "lib"]\n'


class FoundationCatalog(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.files = set()

    def add(self, path, contents=""):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(contents, encoding="utf-8")
        self.files.add(PurePosixPath(path))

    def test_duplicate_libraries_keep_distinct_paths(self):
        for name in ("second", "first"):
            self.add(f"{name}/native/program/Cargo.toml", LIB)
            self.add(f"{name}/native/program/src/lib.rs")
        self.add("Cargo.toml", "[workspace]")
        self.add("clients/Cargo.toml", '[package]\nname="client"')
        self.add("third/asm/Cargo.toml", '[package]\nname="sample"')
        self.add("third/asm/src/custom.s")
        self.add("last/anchor/programs/test/Cargo.toml", LIB + 'name="custom"\npath="entry.rs"')
        self.add("last/anchor/programs/test/entry.rs")
        rows = _discover(self.root, self.files)
        self.assertEqual([r["topic"] for r in rows], ["first", "last", "second", "third"])
        self.assertEqual([r["lib"] for r in rows], ["sample_unit", "custom", "sample_unit", "custom"])
        self.assertEqual(rows[1]["source"], "last/anchor/programs/test/entry.rs")
        self.assertEqual(rows[-1]["path"], "third/asm")
        with patch("scale.foundation.catalog._tracked", return_value=self.files):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                catalog(self.root)

    def test_untracked_source_cannot_replace_missing_entry(self):
        self.add("demo/pinocchio/program/Cargo.toml", LIB)
        source = "demo/pinocchio/program/src/lib.rs"
        self.add(source)
        self.files.remove(PurePosixPath(source))
        with self.assertRaisesRegex(ValueError, "missing tracked"):
            _discover(self.root, self.files)

    def test_assembly_requires_one_source_per_manifest(self):
        self.add("demo/asm/Cargo.toml", '[package]\nname="sample"')
        with self.assertRaisesRegex(ValueError, "one assembly"):
            _discover(self.root, self.files)
        self.add("demo/asm/src/one.s")
        self.add("demo/asm/src/two.s")
        with self.assertRaisesRegex(ValueError, "one assembly"):
            _discover(self.root, self.files)

    def test_reject_wrong_commit_tree_drift_and_hidden_entries(self):
        identity = f"{self.root}\n{COMMIT}\n{TREE}\n"
        files = b"H test/Cargo.toml\0"
        for pin, status, listing in ((identity.replace(COMMIT, "other"), b"", files),
                                     (identity.replace(TREE, "other"), b"", files),
                                     (identity, b" M lib.rs", files),
                                     (identity, b"", b"h lib.rs\0"),
                                     (identity, b"", b"S lib.rs\0")):
            with patch("subprocess.check_output", side_effect=[pin.encode("utf-8"), status, listing]):
                with self.assertRaises(ValueError):
                    _tracked(self.root)
