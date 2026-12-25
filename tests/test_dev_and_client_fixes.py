import base64
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "rootbit.py"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from rb import dev as rb_dev


class DevAndClientFixesTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(CLI), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def test_dataless_signer_account_and_default_status(self):
        src = "\n".join([
            "program signer_demo",
            "input delta:u64",
            "account state mut owned count:u64",
            "account authority signer",
            "state.count = state.count + delta",
            "accept",
        ])
        cases = [
            {
                "inputs": {"delta": 5},
                "accounts": {"state": {"count": 10}},
                "expect": {"state.count": 15},
            },
            {
                "inputs": {"delta": 5},
                "accounts": {"state": {"count": 10}},
                "unsigned": ["authority"],
                "status": 3,
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            p_src = Path(td) / "signer_demo.root"
            p_cases = Path(td) / "cases.json"
            p_src.write_text(src)
            p_cases.write_text(json.dumps(cases))
            res = self.run_cli("test", str(p_src), str(p_cases))
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            lines = [json.loads(line) for line in res.stdout.strip().splitlines()]
            self.assertEqual(lines[0]["status"], 0)
            self.assertEqual(lines[0]["state"]["state.count"], 15)
            self.assertEqual(lines[1]["status"], 3)

    def test_rust_client_outer_lint_attributes_standalone_and_included(self):
        src = "\n".join([
            "program lint_demo",
            "error Unauthorized = 6000",
            "input amountIn:u64",
            "account vaultState mut owned res:u64",
            "require amountIn > 0 else Unauthorized",
            "vaultState.res = amountIn",
            "accept",
        ])
        with tempfile.TemporaryDirectory() as td:
            p_src = Path(td) / "lint_demo.root"
            p_rs = Path(td) / "lint_demo.rs"
            p_src.write_text(src)
            res = self.run_cli(str(p_src), "--emit", "rs", "-o", str(p_rs))
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            rs_text = p_rs.read_text()
            self.assertNotIn("#![allow", rs_text)
            self.assertIn("#[allow(non_snake_case)]\npub struct Args {", rs_text)
            self.assertIn("#[allow(non_snake_case)]\npub struct Accounts {", rs_text)
            self.assertIn("#[allow(non_upper_case_globals)]\npub const ERROR_Unauthorized: u32 = 6000;", rs_text)

            if shutil.which("rustc"):
                # 1. Standalone crate compilation with warnings denied
                standalone = subprocess.run(
                    ["rustc", "--crate-type", "lib", "-D", "warnings", str(p_rs), "-o", str(Path(td) / "libstandalone.rlib")],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(standalone.returncode, 0, standalone.stderr)

                # 2. Included inside an outer module via include!() with warnings denied
                wrapper = Path(td) / "wrapper.rs"
                wrapper.write_text(f'pub mod client {{\n    include!({json.dumps(str(p_rs))});\n}}\n')
                included = subprocess.run(
                    ["rustc", "--crate-type", "lib", "-D", "warnings", str(wrapper), "-o", str(Path(td) / "libwrapper.rlib")],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(included.returncode, 0, included.stderr)

    def test_help_matches_version(self):
        h = self.run_cli("--help")
        v = self.run_cli("--version")
        self.assertEqual(h.returncode, 0)
        self.assertEqual(v.returncode, 0)
        version_str = v.stdout.strip()
        self.assertIn(version_str, h.stdout)

    def test_devnet_configurable_max_tx_size_and_rpc(self):
        with tempfile.TemporaryDirectory() as td:
            def write_tx(name, nbytes):
                p = Path(td) / name
                p.write_text(base64.b64encode(b"\x01" * nbytes).decode())
                return p

            tx_0 = write_tx("tx_0.b64", 0)
            tx_1232 = write_tx("tx_1232.b64", 1232)
            tx_1233 = write_tx("tx_1233.b64", 1233)
            tx_8192 = write_tx("tx_8192.b64", 8192)
            tx_8193 = write_tx("tx_8193.b64", 8193)
            tx_12288 = write_tx("tx_12288.b64", 12288)
            tx_12289 = write_tx("tx_12289.b64", 12289)

            # Local rejections MUST raise ValueError and make ZERO RPC requests
            with mock.patch("urllib.request.urlopen") as m_open:
                with self.assertRaisesRegex(ValueError, "invalid transaction size"):
                    rb_dev.devnet(tx_0)
                with self.assertRaisesRegex(ValueError, "invalid transaction size"):
                    rb_dev.devnet(tx_1233)
                with self.assertRaisesRegex(ValueError, "invalid transaction size"):
                    rb_dev.devnet(tx_8193, max_tx_size=8192)
                with self.assertRaisesRegex(ValueError, "invalid transaction size"):
                    rb_dev.devnet(tx_12289, max_tx_size=12288)
                for bad_cap in (0, -1, 12289):
                    with self.assertRaisesRegex(ValueError, "invalid max transaction size"):
                        rb_dev.devnet(tx_1232, max_tx_size=bad_cap)
                for bad_rpc in ("file:///etc/passwd", "https://", "http://", "not-a-url", "ftp://example.com"):
                    with self.assertRaisesRegex(ValueError, "invalid rpc url"):
                        rb_dev.devnet(tx_1232, rpc=bad_rpc)
                m_open.assert_not_called()

            # Exact-limit client-side acceptance (default 1232, configured 8192, configured 12288)
            seen = []

            def fake_urlopen(req, timeout=15):
                payload = json.loads(req.data.decode())
                seen.append((req.full_url, payload["method"], len(base64.b64decode(payload["params"][0]))))
                return io.BytesIO(json.dumps({"result": {"value": {"err": None}}}).encode())

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                rb_dev.run(["devnet", "--simulate", str(tx_1232)])
                rb_dev.run(["devnet", "--simulate", str(tx_8192), "--rpc", "https://rpc.example.invalid", "--max-tx-size", "8192"])
                rb_dev.run(["devnet", "--simulate", str(tx_12288), "--rpc", "https://rpc.example.invalid", "--max-tx-size", "12288"])

            self.assertEqual(seen, [
                ("https://api.devnet.solana.com", "simulateTransaction", 1232),
                ("https://rpc.example.invalid", "simulateTransaction", 8192),
                ("https://rpc.example.invalid", "simulateTransaction", 12288),
            ])


if __name__ == "__main__":
    unittest.main()
