"""Bounds are part of the checked bundle, including the ABI and generated client."""
from pathlib import Path
import unittest

from rb import borsh, bundle_cli, client
from rb.build_profile import NAME


ROOT = Path(__file__).resolve().parents[1]
VISIT = (ROOT / "examples/guestbook/visit.root").read_text(encoding="utf8")
CREATE = (ROOT / "interop/anchor_port/borsh_favorites.root").read_text(encoding="utf8")
FIELDS = "borsh visitor:string[24] tags:vec_string[3,12]"


def build(*sources):
    return bundle_cli.build([dict(tag=i+1, source=s) for i, s in enumerate(sources)], NAME)


class Layout(unittest.TestCase):
    def test_digest_and_mixed_routes(self):
        fixed = VISIT.replace(FIELDS, "")
        image, result = build(fixed, VISIT)
        left, right = [row["abi"] for row in result["bindings"]]
        self.assertEqual((left["format"], left["instructionBytes"]), ("rootbit-abi-1", 9))
        self.assertNotIn("borsh", left)
        self.assertEqual((right["format"], right["fixedInstructionBytes"]), ("rootbit-borsh-1", 9))
        self.assertNotIn("instructionBytes", right)
        self.assertEqual(right["borsh"]["maxBytes"], 80)
        changed, second = build(fixed, VISIT.replace("[24]", "[23]"))
        self.assertNotEqual(changed, image)
        a, b = (v["build_manifest"]["handlers"] for v in (result, second))
        self.assertEqual(a[0], b[0])
        self.assertEqual(a[1]["ir_sha256"], b[1]["ir_sha256"])
        for key in ("source_sha256", "abi_sha256", "typescript_sha256"):
            self.assertNotEqual(a[1][key], b[1][key])
        with self.assertRaises(client.UnsupportedClient):
            client.typed(right, rust=True)

    def test_invalid_declarations(self):
        for suffix in ("borsh", "borsh x:string[0]", "borsh tags:vec_string[0,1]",
                       "borsh x:string[1021]", "borsh x:vec_string[8,128]",
                       "borsh x:string[1] x:string[2]", "borsh expected:string[5]",
                       "borsh book:string[5]", FIELDS + "\n" + FIELDS,
                       "borsh " + " ".join(f"x{i}:string[1]" for i in range(9))):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                build(VISIT.replace(FIELDS, suffix))

    def test_store_shape(self):
        for bad in (CREATE.replace("payload:u8[328]", "payload:u8[327]"),
                    CREATE.replace("payload:u8[328]", "payload:u8[328] spare:u8"),
                    CREATE.replace("prefs.payload", "prefs.value"),
                    CREATE.replace("prefs.payload", "user.payload"),
                    CREATE.replace("prefs.payload", "prefs.payload\nprefs.value = 1"),
                    VISIT.replace("accept", "store_borsh book.visits\naccept")):
            with self.subTest(source=bad), self.assertRaises(ValueError):
                build(bad)

    def test_fixture_byte_lengths(self):
        _, spec = borsh.lower(VISIT)
        raw = borsh.encode(spec, dict(visitor="é", tags=["猫", ""]))
        self.assertEqual(raw, bytes.fromhex("02000000 c3a9 02000000 03000000 e78cab 00000000"))
        for visitor, tags in (("é"*13, []), ("", ["é"*7]), ("", [""]*4),
                              ("", "s"), ("\ud800", []), ("", [1])):
            with self.assertRaises(ValueError):
                borsh.encode(spec, dict(visitor=visitor, tags=tags))
