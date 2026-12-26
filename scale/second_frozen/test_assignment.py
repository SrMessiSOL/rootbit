"""Independent checked pubkey stores in a local address book."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rb import ir
from rb.compiler import compile_program
from rb.semantics import analyze


class KeyAssignment(unittest.TestCase):
    def sample(self, value="replacement", target="book.destination", flags="mut owned"):
        return f"""program address_book
checked integers
input replacement:pubkey amount:u64
account book {flags} label:u8 destination:pubkey
account source alias_key:pubkey
{target} = {value}
accept
"""

    def test_valid(self):
        for value in ("replacement", "source.key", "source.alias_key", "book.destination"):
            with self.subTest(value=value):
                blob, model = ir.encode_typed(self.sample(value))
                self.assertIsNotNone(model.analysis.entry)
                self.assertTrue(compile_program(blob)[0])

    def test_invalid(self):
        for opts in (
            {"flags": "owned"},
            {"flags": "mut"},
            {"value": "amount"},
            {"value": "1"},
            {"value": "replacement + 1"},
            {"target": "book.key"},
            {"target": "book.owner"},
            {"target": "book.is_signer", "value": "1"},
            {"target": "book.is_writable", "value": "1"},
            {"target": "source.alias_key"},
        ):
            with self.subTest(**opts), self.assertRaises(ValueError):
                analyze(self.sample(**opts), True)


if __name__ == "__main__":
    unittest.main()
