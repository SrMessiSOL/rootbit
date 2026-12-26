import unittest
from pathlib import Path
from rb import ir, codec
from rb.language import Program
from rb.compiler import compile_program

ROOT = Path(__file__).resolve().parents[1]
PLAIN = "program control\ninput n:u64\nrequire n != 0\naccept\n"
CHECKED = PLAIN.replace("input", "checked integers\ninput")
LOOP = PLAIN.replace("require n != 0", "for i in 0..2\nrequire n != 0\ndone")


class Format(unittest.TestCase):
    def test_modes(self):
        for source, native, prefix, mode in [
            (PLAIN, False, ir.MAGIC, False),
            (PLAIN, True, ir.MAGIC, False),
            (CHECKED, False, ir.EXTENDED + bytes([1]), True),
            (LOOP, True, ir.EXTENDED + bytes([0]), False),
        ]:
            blob = ir.encode(source, native_loops=native)
            self.assertTrue(blob.startswith(prefix))
            self.assertEqual(Program(blob).checked_integers, mode)
            compile_program(blob)
        self.assertFalse(Program(codec.encode(PLAIN)).checked_integers)

    def test_reject(self):
        checked = ir.encode(CHECKED)
        loop = ir.encode(LOOP, native_loops=True)
        for blob, message in [
            (ir.EXTENDED, "truncated"),
            (ir.EXTENDED + bytes([2]), "capabilities"),
            (b"RB\x07\x01", "truncated"),
            (b"RB\x07\x02", "unsupported IR version"),
            (b"RB\x08\x00", "unsupported IR version"),
            (ir.MAGIC + loop[5:], "requires RB 7"),
            (ir.MAGIC + checked[5:], "inconsistent"),
            (ir.EXTENDED + bytes([0]) + checked[5:], "inconsistent"),
            (ir.EXTENDED + bytes([1]) + loop[5:], "inconsistent"),
            (checked[:-1], "truncated"),
            (ir.EXTENDED + bytes(3) + bytes([255]) + bytes(9), "invalid statement"),
        ]:
            with self.subTest(blob=blob[:5]), self.assertRaisesRegex(ValueError, message):
                codec.decode(blob)

    def test_typed_calls(self):
        self.assertIsNone(ir.encode_typed(PLAIN)[1])
        for name, calls in [
            ("ledger_batch", [(None, "apply", "i128")]),
            ("sensor_batch", [("Limits", "next", "u32")]),
            ("risk_window", [("Risk", "mark", "i64"), (None, "adjust", "i64")]),
        ]:
            source = (ROOT / "scale" / (name + ".root")).read_text()
            metadata = {}
            blob, model = ir.encode_typed(source, metadata)
            self.assertEqual(blob, ir.encode(source))
            self.assertIn("integerFields", metadata)
            self.assertEqual(
                [(c.signature.owner, c.signature.name, c.signature.result) for c in model.calls],
                calls,
            )
            for call in model.calls:
                self.assertIn(call.signature, model.signatures)
                self.assertEqual(len(call.operands), len(call.signature.parameters))
                self.assertGreater(call.line, call.signature.line)
            compile_program(blob)

    def test_signature_errors(self):
        source = (ROOT / "scale/ledger_batch.root").read_text()
        for args in ("delta", "delta, all[index]", "all[index], delta, delta"):
            with self.assertRaises(ValueError):
                ir.encode_typed(source.replace("all[index], delta", args))
