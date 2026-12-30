"""Drive the real Rootbit CLI as an independent JSON-RPC stdio client in CI."""
import argparse
from base64 import b64decode
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
CLI = [sys.executable, "-B", str(ROOT / "rootbit.py")]


def run(server, directory):
    count = 0

    def request(method, params):
        nonlocal count
        count += 1
        packet = dict(jsonrpc="2.0", method=method, params=params)
        notify = method.startswith("notifications/")
        if not notify:
            packet["id"] = count
        server.stdin.write(json.dumps(packet) + "\n")
        server.stdin.flush()
        if notify:
            return
        while True:
            line = server.stdout.readline()
            assert line, f"MCP stopped during {method}"
            response = json.loads(line)
            if response.get("method", "").startswith("notifications/"):
                continue
            assert response.get("id") == count and "result" in response, response
            return response["result"]

    def call(name, **kwargs):
        result = request("tools/call", dict(name="rootbit_" + name, arguments=kwargs))
        assert not result.get("isError"), result
        return result["structuredContent"]

    handshake = request("initialize", dict(protocolVersion="2025-11-25", capabilities={},
                        clientInfo=dict(name="rootbit-ci", version="1.0")))
    assert "tools" in handshake["capabilities"]
    request("notifications/initialized", {})
    listing = request("tools/list", {})["tools"]
    names = sorted(t["name"] for t in listing)
    assert names == ["rootbit_client", "rootbit_compile", "rootbit_example",
                     "rootbit_simulate", "rootbit_verify"], names

    fixture = call("example")
    source = fixture["source"]
    compiled = call("compile", source=source, include_elf=True)
    assert compiled["ok"] and compiled["static_profile"], compiled
    verified = call("verify", source=source)
    assert verified["ok"] and verified["verification"]["status"] == "proved", verified
    client = call("client", source=source)
    assert client["ok"], client

    # Compare against the public CLI, including all generated TypeScript bytes.
    path = directory / "bounded.root"
    path.write_text(source)
    def build(fmt):
        output = path.with_suffix("." + fmt)
        subprocess.run([*CLI, str(path), "--emit", fmt, "-o", str(output)], check=True)
        return output.read_bytes()
    image = build("so")
    assert b64decode(compiled["elf_base64"], validate=True) == image
    assert compiled["elf_bytes"] == len(image)
    assert json.loads(build("idl")) == client["abi"]
    assert build("ts") == client["typescript"].encode()
    expected = sha256(image).hexdigest()
    success = call("simulate", **fixture)
    assert success["ok"] and success["status"] == 0 and success["compute_units"] > 0, success
    assert success["accounts"] == {"state": {"quote": 1994}} and success["fee"] == 10000
    rejected = call("simulate", **{**fixture, "inputs": {"amount": 1000001}})
    assert rejected["ok"] and rejected["status"] == 13, rejected
    assert rejected["accounts"] == fixture["accounts"] and rejected["fee"] == 10000
    for result in (compiled, verified, client, success, rejected):
        assert result["elf_sha256"] == expected
    bad = call("verify", source=source.replace("997000000", "996999999"))
    assert not bad["ok"] and bad["verification"]["status"] == "counterexample", bad
    empty = call("verify", source=(ROOT / "rb/templates/counter.root").read_text())
    assert not empty["ok"] and empty["verification"]["status"] == "inconclusive", empty
    for invalid in (str(path), "program invalid\nnot_a_statement\n", "x" * 16385):
        assert not call("compile", source=invalid)["ok"]
    for inputs in ({"amount": True}, {"amount": -1}, {}, {"amount": 1, "spare": 0}):
        assert not call("simulate", **{**fixture, "inputs": inputs})["ok"]
    final = call("compile", source=source)
    assert final["elf_sha256"] == expected and "elf_base64" not in final
    return dict(protocol=handshake["protocolVersion"], tools=names, elf_bytes=len(image),
                elf_sha256=expected, requests=count, success=success, rejected=rejected,
                verification=verified["verification"], counterexample=bad["verification"],
                no_obligation=empty["verification"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--server", type=Path, help="Packaged Rootbit CLI to compare against source")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("CI requires assertions")
    command = [str(args.server.resolve())] if args.server else CLI
    with TemporaryDirectory() as tmp, subprocess.Popen(
        [*command, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=tmp
    ) as server:
        try:
            report = run(server, Path(tmp))
            server.stdin.close()
            assert server.wait(timeout=15) == 0
        finally:
            if server.poll() is None:
                server.kill()
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print("MCP stdio", json.dumps(report))


if __name__ == "__main__":
    main()
