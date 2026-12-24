"""Run with Python 3.10+ using only the standard library."""
import json
import unittest
from pathlib import Path

from import_core import translate
from anchor_assignment import import_assignment


def read(name):
    return Path(__file__).with_name(name).read_text(encoding="utf-8")


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.source = read("assignment.rs")
        self.idl = json.loads(read("assignment.json"))

    def anchor(self):
        return import_assignment(self.source, self.idl, "set_data")

    def test_checked_rust(self):
        self.assertEqual(translate(read("counter.rs")), read("counter.root"))

    def test_unchecked_rust(self):
        with self.assertRaises(ValueError):
            translate(read("counter.rs").replace(".checked_add(delta)?", " + delta"))

    def test_anchor(self):
        self.assertEqual(self.anchor(), read("set_data.root"))

    def test_extra_signer(self):
        self.source = self.source.replace("account(mut)", "account(mut, signer)")
        with self.assertRaisesRegex(ValueError, "unsupported context"):
            self.anchor()

    def test_changed_expression(self):
        self.source = self.source.replace("= data;", "= data + 1;")
        with self.assertRaisesRegex(ValueError, "direct assignment"):
            self.anchor()

    def test_read_only(self):
        self.idl["instructions"][0]["accounts"][0]["writable"] = False
        with self.assertRaisesRegex(ValueError, "account constraints"):
            self.anchor()

    def test_field_width(self):
        self.idl["types"][0]["type"]["fields"][0]["type"] = "u32"
        with self.assertRaisesRegex(ValueError, "layout mismatch"):
            self.anchor()


if __name__ == "__main__":
    unittest.main(verbosity=2)
