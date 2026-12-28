"""No external binaries required for ABI and log oracle checks."""
from importlib.util import find_spec
import json
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(find_spec("solders"), "solders required")
class FoundationLogs(unittest.TestCase):
    def test_carnival_game_uses_same_signed_wire_and_preserves_spaces(self):
        from scale.foundation import logs
        image = logs.build(logs.CARNIVAL, "native")
        cases = list(logs.fixtures(logs.CARNIVAL, "native"))
        self.assertEqual(cases, list(logs.fixtures(logs.CARNIVAL, "pinocchio")))
        self.assertEqual(len(cases), 12)
        self.assertEqual({c[2]["tickets"] for c in cases}, {0, 2, 3, 4294967295})
        for address, data, params, expected, peer in cases:
            self.assertEqual(expected, peer)
            name = params["visitor"]
            def string(s):
                return pack("<I", len(s)) + s.encode("ascii")
            args = pack("<II", params["height"], params["tickets"])
            self.assertEqual(data, string(name) + args + string("game") + string("Ring Toss"))
            self.assertEqual("teddy bear!" in expected[-1], params["tickets"] >= 3)
            self.assertTrue(expected[-1].startswith("  "))
            logs.check(logs.repeat(image, address, data), address, data, expected)

    def test_carnival_rejects_unknown_lengths_category_or_game(self):
        from scale.foundation import logs
        image = logs.build(logs.CARNIVAL, "pinocchio")
        address, data, *_ = next(logs.fixtures(logs.CARNIVAL, "pinocchio"))
        for at in (0, 20, 24, 28, 32, 40):
            with self.subTest(offset=at):
                bad = bytearray(data)
                bad[at] ^= 1
                self.assertEqual(logs.repeat(image, address, bytes(bad))["outcome"], "rejected")

    def test_anchor_ring_toss_signer_and_exact_trace(self):
        from hashlib import sha256
        from scale.foundation import logs
        image = logs.build(logs.CARNIVAL, "anchor")
        cases = list(logs.fixtures(logs.CARNIVAL, "anchor"))
        self.assertEqual(len(cases), 12)
        for address, data, params, expected, peer in cases:
            self.assertEqual(data, sha256(b"global:play_game").digest()[:8] +
                             pack("<I8sII9s", 8, params["visitor"].encode(), params["tickets"], 9, b"Ring Toss"))
            self.assertEqual(peer, expected)
            self.assertEqual(expected[0], "Instruction: PlayGame")
            self.assertEqual(expected[-1].endswith("teddy bear!"), params["tickets"] >= 3)
            receipt = logs.repeat(image, address, data, payer_meta=True)
            logs.check(receipt, address, data, expected)
        self.assertEqual(logs.repeat(image, address, data)["outcome"], "rejected")

    def test_park_wire_shape_and_message_boundary(self):
        from scale.foundation import logs
        for framework, prefix in (("native", pack("<I", 8)), ("pinocchio", b""),
                                  ("anchor", bytes.fromhex("ea40033c4380922a08000000"))):
            image = logs.build(logs.PARK, framework)
            fixtures = list(logs.cases(logs.PARK, framework))
            self.assertEqual(len(fixtures), 12)
            self.assertEqual({c[3] for c in fixtures}, {0, 5, 6, 4294967295})
            for address, data, visitor, height in fixtures:
                self.assertEqual(data, prefix + visitor.encode("ascii") + pack("<I", height))
                self.assertEqual(len(visitor), 8)
                expected = logs.messages(framework, address, visitor, height, True)
                self.assertEqual("Congratulations" in expected[-1], height >= 6)
                self.assertEqual(expected[-2], f"Welcome to the park, {visitor}!")
                logs.check(logs.repeat(image, address, data), address, data, expected)

    def test_malformed_rootbit_inputs_are_not_positive_evidence(self):
        from scale.foundation import logs
        for framework in ("native", "pinocchio", "anchor"):
            image = logs.build(logs.PARK, framework)
            address, data, _, _ = next(logs.cases(logs.PARK, framework))
            wrong = [data[:-1], data + b"!", data[:-12] + b"\x80" + data[-11:]]
            if framework != "pinocchio":
                wrong.append(data[:-16] + pack("<I", 7) + data[-12:])
            if framework == "anchor":
                wrong.append(b"\x00" + data[1:])
            for payload in wrong:
                self.assertEqual(logs.repeat(image, address, payload)["outcome"], "rejected")

    def test_greeting_renderings_and_banner_are_checked_separately(self):
        from scale.foundation import logs
        for framework in ("native", "pinocchio", "anchor"):
            image = logs.build(logs.HELLO, framework)
            for address, data, _, _ in logs.cases(logs.HELLO, framework):
                self.assertEqual(data, bytes.fromhex("95763bdcc47fa1b3") if framework == "anchor" else b"")
                expected = logs.messages(framework, address, None, None, False)
                upstream = logs.messages(framework, address, None, None, True)
                receipt = logs.repeat(image, address, data)
                logs.check(receipt, address, data, expected)
                self.assertEqual(expected[-1], address)
                for changed in (upstream, expected[:-1] + ["wrong ID"], expected + ["extra"], expected[1:]):
                    with self.assertRaises(ValueError):
                        logs.check(receipt, address, data, changed)
                if framework == "anchor":
                    self.assertEqual(expected[0], "Instruction: Hello")
                    self.assertEqual(logs.repeat(image, address, bytes(8))["outcome"], "rejected")

    def test_inventory_rejects_duplicates_wrong_commit_or_image(self):
        from scale.foundation import logs
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            inventory = root / "foundation.json"
            path = "basics/hello-solana/native/program"
            image = root / (path + ".so")
            image.parent.mkdir(parents=True)
            image.write_bytes(b"bad")
            row = dict(path=path, topic="basics/hello-solana", framework="native",
                       program_id=logs.DEFAULT_ID, elf_sha256="0"*64, elf_bytes=3)
            for commit, rows, message in (("other", [row], "inventory"),
                                          (logs.COMMIT, [row, row], "inventory"),
                                          (logs.COMMIT, [row], "image")):
                inventory.write_text(json.dumps(dict(commit=commit, rows=rows)), encoding="utf8")
                with self.assertRaisesRegex(ValueError, message):
                    logs.run("core", inventory, root)
