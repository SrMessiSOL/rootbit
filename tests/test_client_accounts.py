"""Generated clients must preserve fixed keys and never omit account roles.

RB ABI 1 cannot describe a required duplicate or a variable account list.
Reject those exports before writing any file. The programs still build.
"""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from rb import client, ir
from rb.language import Program


ROOT = Path(__file__).resolve().parents[1]
ALIAS = """program mirror
checked integers
account payer signer
account same alias payer
accept
"""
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
    def test_required_accounts_are_never_silently_dropped(self):
        with TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "input.root", Path(tmp) / "result"
            cli = [sys.executable, "-B", str(ROOT / "rootbit.py"), str(src), "-o", str(out)]
            for source, reason in ((ALIAS, "alias"), (LOOKUP, "remaining")):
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

    def test_pinned_keys_are_fixed_in_every_client(self):
        for key in ("11111111111111111111111111111111", "SysvarC1ock11111111111111111111111111111111"):
            text = f'program station\nchecked integers\naccount feed pinned "{key}"\naccept\n'
            abi = client.interface(Program(ir.encode(text)))
            self.assertEqual(abi["accounts"][0]["address"], key)
            self.assertIn(key, client.sdk(abi))
            self.assertIn(f'pubkey:"{key}"', client.typed(abi))
            self.assertNotIn("keys.key_feed", client.typed(abi, rust=True))
