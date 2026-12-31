"""Read-only RPC request contract proposed in #29. All transports are mocked."""
import base64
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from rb import dev


class DevnetSimulation(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tx = Path(directory.name) / "payload.txt"
        transport = patch("urllib.request.urlopen")
        self.rpc = transport.start()
        self.addCleanup(transport.stop)
        self.rpc.side_effect = lambda request, timeout: io.BytesIO(
            b'{"jsonrpc":"2.0","id":1,"result":{"value":{"err":null}}}')

    def invoke(self, *options, size=None):
        args = ["devnet", *options]
        if size is not None:
            self.tx.write_bytes(base64.b64encode(b"\x88" * size) + b"\n")
            args.extend(["--simulate", str(self.tx)])
        with redirect_stdout(io.StringIO()) as output:
            dev.run(args)
        return json.loads(output.getvalue())

    def test_read_only_default_and_custom(self):
        for options, endpoint in [
            ([], "https://api.devnet.solana.com"),
            (["--rpc", "http://[::1]:8899"], "http://[::1]:8899"),
        ]:
            with self.subTest(endpoint=endpoint):
                self.rpc.reset_mock()
                self.invoke(*options)
                self.rpc.assert_called_once()
                request = self.rpc.call_args.args[0]
                self.assertEqual(request.full_url, endpoint)
                self.assertEqual(json.loads(request.data),
                                 {"jsonrpc":"2.0","id":1,"method":"getVersion","params":[]})

    def test_decoded_size_and_request(self):
        for limit in (None, 1, 1232, 8192, 12288):
            options = [] if limit is None else ["--max-tx-size", str(limit)]
            size = limit or 1232
            url = "https://example.invalid/rpc?cluster=test"
            with self.subTest(limit=limit):
                self.rpc.reset_mock()
                self.invoke("--rpc", url, *options, size=size)
                self.rpc.assert_called_once()
                request = self.rpc.call_args.args[0]
                self.assertEqual(request.full_url, url)
                self.assertEqual(request.get_method(), "POST")
                obj = json.loads(request.data)
                self.assertEqual(obj["method"], "simulateTransaction")
                self.assertEqual(base64.b64decode(obj["params"][0]), b"\x88" * size)
                self.assertEqual(obj["params"][1], {"encoding":"base64", "sigVerify":False,
                                                   "replaceRecentBlockhash":True})
                self.rpc.reset_mock()
                for outside in (0, size + 1):
                    with self.assertRaisesRegex(ValueError, "invalid transaction size"):
                        self.invoke(*options, size=outside)
                self.rpc.assert_not_called()

    def test_rejected_before_transport(self):
        for limit in ("-1", "0", "12289"):
            with self.assertRaisesRegex(ValueError, "invalid max transaction size"):
                self.invoke("--max-tx-size", limit, size=12)
        for bad in ("", "ftp://host", "https://", "http://:8899", "file:///tmp", "bad",
                    "https://host:abc", "https://host:65536", "https://[::1", "https://host:",
                    "http://user@host", "https://a b", "https://a\nb", "http://host#frag"):
            with self.subTest(url=bad), self.assertRaisesRegex(ValueError, "invalid rpc url"):
                self.invoke("--rpc", bad)
        self.tx.write_text("!!!!", encoding="ascii")
        with self.assertRaises(ValueError):
            self.invoke("--simulate", str(self.tx))
        self.rpc.assert_not_called()

    def test_rpc_failure_is_not_accepted(self):
        self.rpc.side_effect = lambda request, timeout: io.BytesIO(
            b'{"result":{"value":{"err":"BlockhashNotFound"}}}')
        with self.assertRaisesRegex(ValueError, "simulation failed"):
            self.invoke(size=12)
        self.rpc.assert_called_once()
