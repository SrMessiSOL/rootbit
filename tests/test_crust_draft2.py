"""Offline interface controls. The Actions job checks the real pinned receipts."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from interop.crust import draft2, pilot


class Draft2Inputs(unittest.TestCase):
    def setUp(self):
        args = [dict(amount=str(i), bump=0, owner="42" * 32) for i in range(32)]
        self.inputs = dict(profile="rootbit-abi-1", manifest="a" * 64,
                           accounts=[dict(name="authority", key="01" * 32)], cases=args)
        self.expected = dict(profile=self.inputs["profile"], manifest=self.inputs["manifest"],
                             cases=[dict(args=arg, metas=[["authority", "01" * 32, True, True]])
                                    for arg in args])

    def test_input_only_order_and_types(self):
        draft2.check_inputs(self.expected, self.inputs)
        for fault in ("extra", "order", "key", "type", "missing"):
            changed = deepcopy(self.inputs)
            if fault == "extra":
                changed["cases"][0]["wire"] = "00"
            elif fault == "order":
                changed["cases"].reverse()
            elif fault == "key":
                changed["accounts"][0]["key"] = "02" * 32
            elif fault == "type":
                changed["cases"][0]["bump"] = False
            else:
                changed["cases"].pop()
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                draft2.check_inputs(self.expected, changed)

    def test_duplicate_even_when_both_files_agree(self):
        self.expected["cases"][1] = self.expected["cases"][0]
        self.inputs["cases"][1] = self.inputs["cases"][0]
        with self.assertRaises(ValueError):
            draft2.check_inputs(self.expected, self.inputs)

    def test_pinned_bytes_before_json_comparison(self):
        with TemporaryDirectory() as tmp:
            peer = Path(tmp) / "peer.json"
            pilot.write(peer, self.inputs)
            digest = sha256(peer.read_bytes()).hexdigest()
            self.assertEqual(pilot.read_with_digest(peer, digest), (self.inputs, digest))
            peer.write_bytes(peer.read_bytes() + b" ")
            self.assertEqual(pilot.read(peer), self.inputs)
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                pilot.read_with_digest(peer, digest)
            peer.write_bytes(b'{"wire":"01","wire":"02"}')
            with self.assertRaisesRegex(ValueError, "duplicate key"):
                pilot.read_with_digest(peer, sha256(peer.read_bytes()).hexdigest())
            peer.write_bytes(b" " * 2_000_001)
            with self.assertRaisesRegex(ValueError, "oversized"):
                pilot.read_with_digest(peer)
