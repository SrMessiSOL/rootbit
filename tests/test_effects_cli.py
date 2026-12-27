"""The public source command must bind all claimed writes to a single exact ELF."""
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
from shutil import copytree
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(find_spec("z3"), "requires z3-solver")
class EffectsCLI(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.work = copytree(ROOT / "scale/effects", self.tmp / "inputs")
        self.recipe = self.work / "example.json"
        self.doc = json.loads(self.recipe.read_text())
        self.output = self.tmp / "output.so"

    def cli(self, *args, ok=True):
        child = subprocess.run([sys.executable, "-B", str(ROOT / "rootbit.py"), "effects",
                                str(self.recipe), *args], cwd=self.tmp, text=True, capture_output=True)
        self.assertEqual(child.returncode, 0 if ok else 1, child.stderr + child.stdout)
        record = json.loads(child.stdout)
        self.assertEqual(record["status"], "checked" if ok else "inconclusive")
        return record

    def test_exact_rebuild_and_read_only_comparison(self):
        report = self.cli("-o", self.output)
        image = self.output.read_bytes()
        self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
        self.assertEqual(report, self.cli("--against", self.output))
        first, second = report["effects"]
        self.assertEqual(first["assignments"][0]["capacity"], 32)
        self.assertTrue(second["close"]["recipient_signer"])
        self.cli("-o", self.output, ok=False)
        self.assertEqual(self.output.read_bytes(), image)
        self.doc["dispatch_order"].reverse()
        self.recipe.write_text(json.dumps(self.doc))
        self.cli("--against", self.output, ok=False)
        self.assertEqual(self.output.read_bytes(), image)
        self.doc["dispatch_order"].reverse()
        self.recipe.write_text(json.dumps(self.doc))
        self.output.write_bytes(image[:-1] + bytes([image[-1] ^ 1]))
        self.cli("--against", self.output, ok=False)

    def test_contract_drift_and_unknown_input_never_emit(self):
        original = self.recipe.read_text()
        for old, new in (("distance", "serial"), ("true", "1"), ("false", "true"),
                         ('"tag": 7', '"tag": 4'), ('"tag": 4', '"tag": 4, "tag": 4'),
                         ('"dispatch_order"', '"ignored"')):
            self.recipe.write_text(original.replace(old, new))
            self.cli("-o", self.output, ok=False)
            self.assertFalse(self.output.exists())

    def test_no_hidden_writes_and_no_implicit_authority_change(self):
        path = self.work / "mileage.root"
        src = path.read_text()
        for stmt in ("fleet.version = delta", "store64(fleet.vehicles, 0, delta)"):
            path.write_text(src.replace("accept", stmt + "\naccept"))
            self.cli("-o", self.output, ok=False)
            self.assertFalse(self.output.exists())
        path.write_text(src)
        path = self.work / "receipt.root"
        path.write_text(path.read_text().replace("mut signer", "mut").replace(
            "receipt.refund)", "public_refund(receipt.refund))"))
        self.cli("-o", self.output, ok=False)
        self.assertFalse(self.output.exists())
        self.doc["routes"][1]["close"].update(public_refund=True, recipient_signer=False)
        self.recipe.write_text(json.dumps(self.doc))
        self.assertTrue(self.cli()["effects"][1]["close"]["public_refund"])

    def test_direct_and_dynamic_order_is_part_of_the_contract(self):
        self.recipe = self.work / "mixed.json"
        original = json.loads(self.recipe.read_text())
        fields = self.cli()["effects"][0]["assignments"]
        self.assertEqual([f["field"] for f in fields], ["revision", "count", "total", "last"])
        self.assertEqual((fields[1]["origin"], fields[1]["capacity"]), (2, 32))
        self.assertEqual([len(f["pcs"]) for f in fields], [2, 1, 2, 4])
        for options in ({"wide_ratio": 1}, {"early_cpi": True}, {"_trace": True}):
            self.recipe.write_text(json.dumps(dict(original, options=options)))
            self.cli(ok=False)
        original["routes"][0]["fields"].reverse()
        self.recipe.write_text(json.dumps(original))
        self.cli("-o", self.output, ok=False)
        self.assertFalse(self.output.exists())
