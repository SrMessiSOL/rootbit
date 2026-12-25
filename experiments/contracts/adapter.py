"""Experimental trusted-source adapter. No changes to the public language."""
import json
from pathlib import Path
import re

from rb import client, ir
from rb.language import Program


def fields(name, kind):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or name == "action":
        raise ValueError("invalid input name")
    if not re.fullmatch(r"[iu](8|16|32|64|128)", kind):
        raise ValueError("unsupported integer")
    width = int(kind[1:])
    unit = 64 if width >= 64 else 8
    return [(f"{name}_{i}", f"u{unit}") for i in range(width // unit)]


def generate(header, inputs, operations):
    """Generate guards and a client contract from the same operation table."""
    if not operations:
        raise ValueError("empty dispatch")
    wire = [(field, typ) for name, kind in inputs.items() for field, typ in fields(name, kind)]
    if len(set(k for k, _ in wire)) != len(wire):
        raise ValueError("ambiguous input")
    lines = [header.rstrip(), "input action:u8" + "".join(f" {n}:{t}" for n, t in wire)]
    base = client.interface(Program(ir.encode("\n".join(lines + ["accept"]) + "\n")))
    roles = {a["name"] for a in base["accounts"]}
    mandatory = {a["name"] for a in base["accounts"] if a["signer"]}
    tags = set()
    plans = []
    for name, (tag, signers, body) in operations.items():
        if type(tag) is not int or not 0 <= tag < 256 or tag in tags:
            raise ValueError("invalid or duplicate tag")
        if not mandatory <= set(signers) <= roles or len(set(signers)) != len(signers):
            raise ValueError("invalid signer list")
        tags.add(tag)
        last = len(tags) == len(operations)
        lines.append(f"require action == {tag} else BadAction" if last else f"if action == {tag}")
        for role in signers:
            if role not in mandatory:
                lines.append(f"require {role}.is_signer == 1 else MissingConsent")
        lines.append(body.strip())
        if not last:
            lines.append("else")
        plans.append(dict(name=name, tag=tag, signers=list(signers)))
    lines += ["end"] * (len(tags) - 1) + ["accept"]
    source = "\n".join(lines) + "\n"
    physical = client.interface(Program(ir.encode(source)))
    expected = [("action", "u8")] + wire
    if [(f["name"], f["type"]) for f in physical["inputs"]] != expected:
        raise ValueError("unexpected wire layout")
    logical = []
    offset = 1
    for name, kind in inputs.items():
        logical.append(dict(name=name, type=kind, offset=offset,
                            parts=[k for k, _ in fields(name, kind)]))
        offset += int(kind[1:]) // 8
    if physical["instructionBytes"] != offset:
        raise ValueError("unexpected instruction size")
    contract = dict(format="experimental-instructions-1", operations=plans,
                    parameters=logical, wire=physical)
    return source, contract


def emit(out, source, contract):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "program.root").write_text(source)
    (out / "abi.json").write_text(json.dumps(contract, indent=2) + "\n")
    (out / "wire.mjs").write_text(client.sdk(contract["wire"]))
    js = Path(__file__).with_name("client.mjs").read_text()
    (out / "client.mjs").write_text("export const contract = " + json.dumps(contract) + ";\n" + js)
