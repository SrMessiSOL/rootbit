"""The independent model must still run if no Foundation ELFs are present."""
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders"), "solders required")
class FoundationPairs(unittest.TestCase):
    def test_distinguish_model_from_real_peers_and_preserve_permissions(self):
        from scale.foundation import paired
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                paired.run(path)
            rows = paired.run(path, allow_missing=True)
            paired.save(rows, path)
            report = json.loads((path / "foundation-pairs.json").read_text(encoding="utf8"))
            self.assertEqual(rows, report["rows"])
            self.assertEqual((path / "foundation-pairs.md").read_text(encoding="utf8").count("| model-only |"), 6)
        self.assertEqual([len(r["cases"]) for r in rows], [5, 5, 8, 8, 5, 5])
        self.assertEqual(rows[0]["rootbit_sha256"], rows[1]["rootbit_sha256"])
        self.assertEqual(rows[0]["cases"][-1]["error"], "NotEnoughAccountKeys")
        for row in rows:
            self.assertEqual(row["status"], "model-only")
            self.assertIsNone(row["upstream_sha256"])
            self.assertTrue(all(c["upstream_cu"] is None and c["rootbit_cu"] > 0 for c in row["cases"]))
        native, pinocchio = [next(c for c in r["cases"] if c["name"] == "unsigned") for r in rows[2:4]]
        self.assertIsNone(native["error"])
        self.assertEqual(pinocchio["error"], "MissingRequiredSignature")
        self.assertEqual(native["tx_sha256"], pinocchio["tx_sha256"])
        for lever in rows[4:]:
            self.assertEqual(lever["cases"][-1]["error"], "InvalidInstructionData")
        self.assertNotEqual(rows[4]["cases"][0]["tx_sha256"], rows[5]["cases"][0]["tx_sha256"])

    def test_a_wrong_peer_is_never_reported_as_a_match(self):
        from scale.foundation import paired
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "basics/counter/native/program.so"
            path.parent.mkdir(parents=True)
            path.write_bytes(paired.compile_example("checking-accounts", "native"))
            with self.assertRaisesRegex(ValueError, "NotEnoughAccountKeys"):
                paired.run(Path(tmp), allow_missing=True)
