import unittest
from pathlib import Path
from rb.semantics import analyze


class TransferAnalysis(unittest.TestCase):
    def test_effects(self):
        for name, origin in (("deposit", "transaction"), ("withdraw", "pda")):
            source = (
                Path(__file__).resolve().parents[1]
                / "tests" / "data" / "v4"
                / (name + "_transfer.root")
            ).read_text()
            model = analyze(source, True)
            (call,) = model.invocations
            self.assertEqual(call.metas[-1][-1], origin)
            self.assertEqual(call.payload, (("u8", "3"), ("u64", "qty")))
            for a, b in [
                ("user mut token", "user token"),
                ("u8(3)", "u8(256)"),
                ("write(user)", "sign(custody)"),
                ("u64(qty)", "u64(amount)"),
            ]:
                with self.subTest(name=name, change=b), self.assertRaises(ValueError):
                    analyze(source.replace(a, b), True)
