"""Data-only checks for the comparison interface of the Crust pilot."""
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from interop.crust import pilot


class PilotReceipts(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.inputs = self.directory / "pilot-inputs.json"
        self.local = self.directory / "runtime-rootbit.json"
        # The comparison command treats the ELF and transaction wires as bytes.
        # Actual signatures and VM behavior are exercised by interop.crust.check.
        self.image = self.directory / "vault.so"
        self.image.write_bytes(b"mock program")
        elf = sha256(self.image.read_bytes()).hexdigest()
        tx = b"mock repeated transaction"
        tx_hash = sha256(tx).hexdigest()
        vectors = [dict(id=i, transaction_sha256=tx_hash,
                        signed_tx_b64=b64encode(tx).decode(), initial_accounts=[]) for i in range(35)]
        pilot.write(self.inputs, dict(schema=pilot.SCHEMA, elf_sha256=elf, cases=vectors))
        rows = [dict(id=i, transaction_sha256=tx_hash, error=17 if i == 34 else None,
                     failed_instruction=1 if i == 34 else None, inner_calls=0, fee=10000,
                     rolled_back_prior_instruction=i == 34, final_accounts=[dict(lamports="100")])
                for i in range(35)]
        receipt = dict(schema=pilot.SCHEMA, producer="rootbit", revision="a" * 40,
                       inputs_sha256=sha256(self.inputs.read_bytes()).hexdigest(),
                       elf_sha256=elf, cases=rows)
        pilot.write(self.local, receipt)

    def test_negative_controls_and_peer_identity(self):
        _, local = pilot.reference(self.directory)
        self.assertEqual(len(pilot.controls(local)), 14)
        version = "b" * 40
        peer = dict(local, producer="crust", revision=version)
        pilot.compare(local, peer, version)
        for invalid in ("", "c" * 40, "a" * 40, "b" * 39):
            with self.subTest(revision=invalid), self.assertRaises(ValueError):
                pilot.compare(local, peer, invalid)
        with self.assertRaises(ValueError):
            pilot.compare(local, dict(peer, extraneous=True), version)

    def test_changed_elf_or_inputs(self):
        for path in (self.image, self.inputs):
            data = path.read_bytes()
            path.write_bytes(data + b" ")
            with self.subTest(name=path.name), self.assertRaises(ValueError):
                pilot.reference(self.directory)
            path.write_bytes(data)

    def test_changed_tx_digest_duplicate_id_and_missing_case(self):
        for fault in ("hash", "id", "count"):
            obj = pilot.read(self.local)
            if fault == "hash":
                obj["cases"][-1]["transaction_sha256"] = "0" * 64
            elif fault == "id":
                obj["cases"][-1]["id"] = 33
            else:
                obj["cases"].pop()
            data = self.local.read_bytes()
            pilot.write(self.local, obj)
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                pilot.reference(self.directory)
            self.local.write_bytes(data)

    def test_duplicate_json_field(self):
        peer = self.directory / "runtime-crust.json"
        peer.write_text('{"cases":[{"fee":0,"fee":10000}]}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate key"):
            pilot.read(peer)
