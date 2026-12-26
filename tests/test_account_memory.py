import unittest
from rb.semantics import analyze


class Memory(unittest.TestCase):
    def test_types(self):
        for expr in (
            "load64(offset, 0)",
            "load64(a, signed)",
            "data_len(offset)",
            "load64(a)",
            "load64(a, -1)",
            "data_len(a, 1)",
        ):
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                analyze(
                    f"program example\nchecked integers\ninput offset:u64 signed:i64\naccount a\nlet x:u64 = {expr}\naccept\n",
                    True,
                )

    def test_entry(self):
        model = analyze(
            "program example\nchecked integers\naccount a\nlet x:u64 = load64(a, data_len(a) - 8)\naccept\n",
            True,
        )
        self.assertTrue(model.entry)
