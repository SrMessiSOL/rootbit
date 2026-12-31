"""Recreate the ABI v2 receipt and check both pinned Crust JSON files."""
import json
import platform
import subprocess
import sys
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from struct import pack
from urllib.request import urlopen

from . import pilot
from .runtime import replay


HERE = Path(__file__).resolve().parent
INPUT_REV = "689eaa5754409e560cdfce53517d835b8b3c326a"
CRUST_REV = "aba309255f0a7966a507b225a27e0319a7649fd6"
MANIFEST = "5e0403671df2250ee5ce96f05740bb9e0979e336c6e620519879ed81519c522b"
INPUT_HASH = "dd55f0dc247f850d844df9c3e41c340a61fa948a83307f10c39b551d92a1e825"
RECEIPTS = {"ts": "715fdcd394538297be861a8a0144631141756d63",
            "rust": "94ffc31c893e79ec52863e56c71f5b0d86f05b92"}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def read_json(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def download(url_path, dest, blob):
    url = "https://raw.githubusercontent.com/" + url_path
    with urlopen(url, timeout=45) as stream:
        raw = stream.read(100_000)
    git_blob = subprocess.check_output(["git", "hash-object", "--stdin"], input=raw)
    if git_blob.decode().strip() != blob:
        raise ValueError(f"unexpected Git blob for {url}")
    dest.write_bytes(raw)
    return sha256(raw).hexdigest()


def reference(inputs):
    """Fixed ABI contract derived separately from either client implementation."""
    roles = [("authority", True, True), ("delegate", True, False),
             ("vault", False, True), ("mint", False, False)]
    accounts = {a["name"]: a["key"] for a in inputs["accounts"]}
    metas = [[name, accounts[name], signer, writable] for name, signer, writable in roles]
    if len(inputs["cases"]) != 32 or inputs["manifest"] != MANIFEST:
        raise ValueError("wrong peer fixture")
    cases = []
    for args in inputs["cases"]:
        wire = pack("<QB", int(args["amount"]), args["bump"]) + bytes.fromhex(args["owner"])
        if len(wire) != 41:
            raise ValueError("unexpected public key length")
        cases.append(dict(args=args, wire=wire.hex(), metas=metas))
    return dict(profile="rootbit-abi-1", manifest=MANIFEST, cases=cases,
                errors=dict(unauthorized=16, insufficient_funds=17, invalid_amount=18))


def compare(expected, actual, name):
    # Compare JSON types as well as values (True == 1 in Python).
    def canonical(value):
        return json.dumps(value, sort_keys=True, allow_nan=False)

    if canonical(expected) != canonical(actual):
        for i, case in enumerate(actual.get("cases", [])[:32]):
            if canonical(case) != canonical(expected["cases"][i]):
                raise ValueError(f"{name} case {i} mismatch: {case!r}")
        raise ValueError(f"{name} receipt shape, case count, digest or error map differs")


def controls(receipt):
    failures = []
    for label in ("wire", "order", "signer", "writable", "error", "count"):
        altered = deepcopy(receipt)
        row = altered["cases"][0]
        if label == "wire":
            row["wire"] = "ff" + row["wire"][2:]
        elif label == "order":
            row["metas"].reverse()
        elif label == "signer":
            row["metas"][1][2] = False
        elif label == "writable":
            row["metas"][2][3] = 1
        elif label == "error":
            altered["errors"]["invalid_amount"] += 6000
        else:
            altered["cases"].pop()
        try:
            compare(receipt, altered, label)
        except ValueError:
            failures.append(label)
        else:
            raise ValueError(f"accepted changed {label}")
    return failures


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    inputs = out / "peer-inputs.json"
    digest = download(f"SrMessiSOL/rootbit-dev/{INPUT_REV}/protocols/rootbit-abi-1/{inputs.name}",
                      inputs, "820cc4e88e60d3efb860918a31de92c178454ac2")
    if digest != INPUT_HASH:
        raise ValueError("peer input digest")
    expected = reference(read_json(inputs))
    for mode, filename in [("idl", "vault.json"), ("ts", "vault.mts"), ("so", "vault.so")]:
        subprocess.run([sys.executable, "-B", "rootbit.py", HERE / "vault.root",
                        "--profile", "experimental", "--emit", mode, "-o", out / filename], check=True)
    receipt = out / "rootbit.json"
    receipt.write_bytes(subprocess.check_output(["node", HERE / "receipt.mjs", out / "vault.mts",
                                                 out / "vault.json", inputs]))
    generated = read_json(receipt)
    compare(expected, generated, "Rootbit TypeScript")
    rejected = controls(generated)
    peers = {}
    for language, blob in RECEIPTS.items():
        path = out / f"peer-receipt-{language}.json"
        peers[language] = download(f"Solizardking/Crust/{CRUST_REV}/fixtures/rootbit-abi-1/v2/{path.name}",
                                   path, blob)
        compare(expected, read_json(path), f"Crust {language}")
        print(f"Crust {language} receipt and Rootbit TypeScript match the model on 32 cases")
    print("Rejected mutations:", ", ".join(rejected))
    image = (out / "vault.so").read_bytes()
    vectors = []
    signed = replay(image, generated["cases"], vectors=vectors)
    report = dict(rootbit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                  python=platform.python_version(), solders=version("solders"),
                  node=subprocess.check_output(["node", "--version"], text=True).strip(),
                  profile="experimental", manifest_sha256=MANIFEST, elf_sha256=sha256(image).hexdigest(),
                  inputs_revision=INPUT_REV, inputs_sha256=digest, receipts_revision=CRUST_REV,
                  peer_sha256=peers, encoding_cases=32, rejected_mutations=rejected,
                  rootbit_signed_replay=signed)
    report["pilot"] = pilot.export(out, vectors, report)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Rootbit ELF only: {len(signed)} signed LiteSVM transactions including rollback")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
