"""Generated clients must preserve fixed keys and never omit account roles.

RB ABI 1 cannot describe a required duplicate or a variable account list.
Reject those exports before writing any file. The programs still build.
"""
from base64 import b64decode
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from rb import client, ir
from rb.language import Program
from rb.compiler import compile_program
from rb.play import compile_text


ROOT = Path(__file__).resolve().parents[1]
ALIAS = """program mirror
checked integers
account payer signer
account same alias payer
accept
"""
REPEATED = """program relay
checked integers
callee source "11111111111111111111111111111111"
callee destination "11111111111111111111111111111111"
accept
"""
RENT = "SysvarRent111111111111111111111111111111111"
LOOKUP = """program weather
checked integers
struct Sensor value:u64
account log mut owned device:pubkey reading:u64
account probes remaining lookup 4
lookup sample = probes[log.device] as Sensor else 63
    log.reading = sample.value
endlookup
accept
"""


class ClientAccounts(unittest.TestCase):
    def test_playground_keeps_the_elf_without_an_incomplete_client(self):
        for source in (ALIAS, REPEATED, LOOKUP):
            with self.subTest(program=source.splitlines()[0]):
                result = compile_text(source)
                self.assertIsNone(result["interface"])
                self.assertIsNone(result["sdk"])
                self.assertIn("rootbit-abi-1", result["clientError"])
                self.assertEqual(result["program"], source.split()[1])
                self.assertEqual(b64decode(result["elf"]), compile_program(ir.encode(source))[0])

    def test_required_accounts_are_never_silently_dropped(self):
        with TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "input.root", Path(tmp) / "result"
            cli = [sys.executable, "-B", str(ROOT / "rootbit.py"), str(src), "-o", str(out)]
            for source, reason in ((ALIAS, "alias"), (LOOKUP, "remaining"), (REPEATED, "duplicate")):
                src.write_text(source, encoding="utf-8")
                subprocess.run(cli, capture_output=True, check=True)
                elf = out.read_bytes()
                self.assertTrue(elf.startswith(b"\x7fELF"))
                for emit in ("idl", "mjs", "ts", "rs"):
                    with self.subTest(reason=reason, emit=emit):
                        result = subprocess.run(cli + ["--emit", emit], capture_output=True, text=True)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn("rootbit-abi-1 cannot represent " + reason, result.stderr)
                        self.assertEqual(out.read_bytes(), elf)

    def test_sysvar_identity_is_checked_across_roles(self):
        text = "program billing\nchecked integers\naccount rent rentvar\naccept\n"
        abi = client.interface(Program(ir.encode(text)))
        self.assertEqual(abi["accounts"][0]["address"], RENT)
        other = text.replace("accept", f'account config pinned "{RENT}"\naccept')
        with self.assertRaisesRegex(ValueError, "cannot represent duplicate"):
            client.interface(Program(ir.encode(other)))

    def test_pinned_keys_are_fixed_in_every_client(self):
        for key in ("11111111111111111111111111111111", "SysvarC1ock11111111111111111111111111111111"):
            text = f'program station\nchecked integers\naccount feed pinned "{key}"\naccept\n'
            abi = client.interface(Program(ir.encode(text)))
            self.assertEqual(abi["accounts"][0]["address"], key)
            self.assertIn(key, client.sdk(abi))
            self.assertIn(f'pubkey:"{key}"', client.typed(abi))
            self.assertNotIn("keys.key_feed", client.typed(abi, rust=True))
