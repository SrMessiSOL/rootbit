"""A model, a rebuilt ELF and its linked store inventory are separate claims."""
from importlib.util import find_spec
import json
from pathlib import Path
from struct import unpack_from
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "VM and solver required")
class FoundationEvidence(unittest.TestCase):
    def test_linked_store_offset_and_expected_width_are_binding(self):
        from scale.foundation import paired as p
        fields = []
        image = bytearray(p.compile_example("counter", "native", fields))
        routes = [(0, (p.HERE / "counter.root").read_text(encoding="utf8"))]
        options = dict(p.OPTIONS, errors={"accounts": "NotEnoughAccountKeys"})
        with self.assertRaisesRegex(ValueError, "write inventory"):
            p.certify_fields(bytes(image), routes, options, [([0], "state", "count", 0, 4)])
        segment = unpack_from("<Q", image, 32)[0]
        start = unpack_from("<Q", image, segment + 8)[0]
        pc, = fields[0]["pcs"]
        image[start + 8*pc + 2] ^= 1
        with self.assertRaisesRegex(ValueError, "unexpected fixed store"):
            p.certify_fields(bytes(image), routes, options, [([0], "state", "count", 0, 8)])

    def test_model_only_does_not_inflate_results(self):
        from scale.foundation import paired as p
        from scale.foundation.catalog import COMMIT
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            rows = p.full_suite()
            self.assertEqual((len(rows), sum(len(r["cases"]) for r in rows)), (13, 97))
            self.assertEqual(sum(len(r.get("fields", [])) for r in rows), 7)
            p.save(rows, out)
            report = json.loads((out / "foundation-pairs.json").read_text(encoding="utf8"))
            self.assertEqual(set(report["totals"].values()), {0})
            self.assertIsNone(report["differences"])
            fake = out / "foundation.json"
            fake.write_text(json.dumps(dict(commit=COMMIT, rows=[])), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "unmatched upstream image"):
                p.full_suite(inventory=fake)
