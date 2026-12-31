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
    assert names == ["rootbit_bundle", "rootbit_certify", "rootbit_client", "rootbit_compile", "rootbit_example",
                     "rootbit_simulate", "rootbit_simulate_batch", "rootbit_simulate_spl", "rootbit_verify"], names

    # One mapped program through the installed protocol and the ordinary CLI.
    handler = (ROOT / "interop/anchor_port/visits.root").read_text(encoding="utf-8")
    routes = [dict(tag=166, source=handler)]
    errors = {"accounts": 3005, "signer.payer": 3010, "pda.page": 2006}
    mapped = call("bundle", routes=routes, errors=errors, include_elf=True)
    assert mapped["ok"] and mapped["build_manifest"]["errors"] == errors, mapped
    invalid = call("bundle", routes=routes, errors={"signer.page": 4})
    assert not invalid["ok"] and "no matching validation check" in invalid["error"], invalid
    error_file = directory / "errors.json"
    error_file.write_text(json.dumps(errors))
    out = directory / "mapped"
    subprocess.run([*CLI, "bundle", "166=" + str(ROOT / "interop/anchor_port/visits.root"),
                    "--profile", "experimental", "--error-map", error_file, "-o", out], check=True)
    assert (out / "program.so").read_bytes() == b64decode(mapped["elf_base64"], validate=True)
    assert json.loads((out / "manifest.json").read_bytes()) == mapped["build_manifest"]
    print("MCP and CLI emitted the same remapped ELF and manifest")

    guest = ROOT / "examples/guestbook/visit.root"
    linked = call("bundle", routes=[dict(tag=7, source=guest.read_text(encoding="utf-8"))], include_elf=True)
    assert linked["ok"], linked
    out = directory / "guestbook"
    subprocess.run([*CLI, "bundle", "7=" + str(guest), "--profile", "experimental", "-o", out], check=True)
    assert (out / "program.so").read_bytes() == b64decode(linked["elf_base64"], validate=True)
    assert json.loads((out / "manifest.json").read_bytes()) == linked["build_manifest"]
    print("MCP and CLI emitted the same bounded Borsh ELF and manifest")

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

    def batch(program, accounts, amounts, status, index, committed):
        result = call("simulate_batch", source=program, accounts=accounts,
                      instructions=[{"amount": n} for n in amounts])
        assert result["ok"] and result["count"] == len(amounts), result
        assert result["status"] == status and result["failed_index"] == index, result
        assert result["accounts"] == committed and result["fee"] == 10000, result
        assert result["compute_units"] > 0 and len(bytes.fromhex(result["transaction_sha256"])) == 32
        return result

    counter = (ROOT / "rb/templates/counter.root").read_text()
    state = {"state": {"value": 7}}
    move = (ROOT / "examples/v24/move.root").read_text()
    balances = {"source": {"value": 7}, "destination": {"value": 2}}
    batches = {
        "counter": batch(counter, state, [2, 3], 0, None, {"state": {"value": 12}}),
        "counter_rollback": batch(counter, state, [2, 0], 13, 1, state),
        "move": batch(move, balances, [3, 4], 0, None,
                      {"source": {"value": 0}, "destination": {"value": 9}}),
        "move_rollback": batch(move, balances, [6, 2], 11, 1, balances),
        "move_first_failure": batch(move, balances, [0, 8], 13, 0, balances),
    }
    for instructions in ([], [{"amount": 2}] * 9, [{"amount": 2}, {"amount": False}]):
        invalid_batch = call("simulate_batch", source=counter, accounts=state, instructions=instructions)
        assert not invalid_batch["ok"] and "transaction_sha256" not in invalid_batch, invalid_batch
    strings = dict(field_encoding="decimal", source=counter, accounts={"state": {"value": "0"}})
    exact = call("simulate", **strings, inputs={"amount": "18446744073709551615"})
    assert exact["ok"] and exact["status"] == 0 and exact["accounts"]["state"]["value"] == "18446744073709551615"
    for value in ("01", "-1", "1e3", "18446744073709551616", 1):
        malformed = call("simulate_batch", **strings, instructions=[{"amount": "1"}, {"amount": value}])
        assert not malformed["ok"] and "transaction_sha256" not in malformed, malformed
    assert not call("simulate", **{**strings, "accounts": state}, inputs={"amount": "1"})["ok"]
    bad = call("verify", source=source.replace("997000000", "996999999"))
    assert not bad["ok"] and bad["verification"]["status"] == "counterexample", bad
    empty = call("verify", source=counter)
    assert not empty["ok"] and empty["verification"]["status"] == "inconclusive", empty
    for invalid in (str(path), "program invalid\nnot_a_statement\n", "x" * 16385):
        assert not call("compile", source=invalid)["ok"]
    for inputs in ({"amount": True}, {"amount": -1}, {}, {"amount": 1, "spare": 0}):
        assert not call("simulate", **{**fixture, "inputs": inputs})["ok"]
    final = call("compile", source=source)
    assert final["elf_sha256"] == expected and "elf_base64" not in final
    assert "build_manifest" not in final
    profiled = call("compile", source=source, profile="experimental")
    manifest = profiled["build_manifest"]
    assert manifest["policy"] == "standard" and manifest["elf_sha256"] == expected
    assert call("client", source=source, profile="experimental")["build_manifest"] == manifest
    certificates = {}
    for example in ("counter", "clamp"):
        text = (ROOT / f"scale/matrix/simple/{example}.root").read_text()
        promise = (ROOT / f"scale/promises/{example}.promise").read_text()
        build = call("compile", source=text, profile="experimental")
        cert = call("certify", source=text, promise=promise, expected_elf_sha256=build["elf_sha256"])
        assert cert["ok"] and cert["verification"]["status"] == "proved", cert
        assert cert["build_manifest"] == build["build_manifest"]
        certificates[example] = dict(elf_sha256=cert["elf_sha256"], promise_sha256=cert["promise_sha256"],
                                     claims=cert["verification"]["claims"])
        stale = call("certify", source=text, promise=promise, expected_elf_sha256="0"*64)
        assert not stale["ok"] and stale["verification"]["status"] == "inconclusive", stale
        if example == "counter":
            false = promise.replace("set state.count = state.count + step", "set state.count = state.count")
            wrong = call("certify", source=text, promise=false, expected_elf_sha256=cert["elf_sha256"])
            assert not wrong["ok"] and wrong["verification"]["status"] == "refuted", wrong

    # A second application caps each classic SPL transfer at four units.
    # Use distinct field names to check that the fixture follows wire roles.
    capped = """program grant
callee classic "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
input quantity:u64
account pool mut token
account recipient mut token
account controller signer
require quantity <= 4
invoke(classic, [write(pool), write(recipient), sign(controller)], [u8(3),u64(quantity)])
accept
"""
    spl = []
    for amounts, status, index, calls, balances in (
            (["3", "4"], 0, None, 2, ["0", "12"]),
            (["3", "5"], 13, 1, 1, ["7", "5"]),
            (["4", "4"], 1, 1, 2, ["7", "5"])):
        result = call("simulate_spl", source=capped, amounts=amounts, profile="experimental")
        assert result["ok"] and result["status"] == status and result["failed_index"] == index, result
        assert result["cpis"] == calls and result["balances"] == balances and result["fee"] == 10000
        assert result["transfers"] == [dict(index=i, amount=amounts[i]) for i in range(calls)]
        spl.append(result)
    for amounts in ([], ["1"]*9, ["0", "01"], [1], ["18446744073709551616"]):
        invalid = call("simulate_spl", source=capped, amounts=amounts)
        assert not invalid["ok"] and "transaction_sha256" not in invalid
    assert not call("simulate_spl", source=counter, amounts=["1"])["ok"]
    return dict(protocol=handshake["protocolVersion"], tools=names, elf_bytes=len(image),
                elf_sha256=expected, requests=count, success=success, rejected=rejected, batches=batches,
                build_manifest=manifest, certificates=certificates, spl=spl,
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
