"""Check the earlier ABI draft against the same encoding receipts as #27."""
from copy import deepcopy
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
import subprocess
import sys

from . import pilot


BASE = "b6f80ebcb9edcb0d93bb168b13f4a65561209752"
SOURCE = "c4fa54b4c8ca692436bd3896d9a581270b220377"
BLOBS = {
    "receipt.json": "2febb787c6220fde0c3c2d88e74d2dcb2ea89108",
    "receipt.schema.json": "20b8e399b71cd0bb4bb76cba4023c4e81cb67600",
    "runtime-vectors.json": "3ec0b1bab38ce0ebc8e41d45edcab929d631a1b2",
}


def check_inputs(expected, inputs):
    rows = expected["cases"]
    cases = [row["args"] for row in rows]
    accounts = [dict(name=m[0], key=m[1]) for m in rows[0]["metas"]]
    projected = dict(profile=expected["profile"], manifest=expected["manifest"],
                     accounts=accounts, cases=cases)
    if (len(cases) != 32 or len(set(map(pilot.canonical, cases))) != 32
            or pilot.canonical(inputs) != pilot.canonical(projected)):
        raise ValueError("expected exactly 32 unique ordered input-only cases and account keys")


def controls(expected, validator, compare):
    rejected = []
    for name in ("count", "wire", "signer", "error", "amount", "bump", "extra", "duplicate",
                 "delegate_writable", "renumbered_error"):
        altered = deepcopy(expected)
        rows = altered["cases"]
        row = rows[0]
        if name == "count":
            rows.pop()
        elif name == "wire":
            row["wire"] = "00"
        elif name == "signer":
            row["metas"][0][2] = 1
        elif name == "error":
            altered["errors"]["unauthorized"] = 6000
        elif name == "amount":
            row["args"]["amount"] = 1
        elif name == "bump":
            row["args"]["bump"] = 256
        elif name == "extra":
            altered["extra"] = True
        elif name == "duplicate":
            rows[1] = row
        elif name == "delegate_writable":
            row["metas"][1][3] = True
        else:
            altered["errors"]["invalid_amount"] = 6018
        if name not in ("delegate_writable", "renumbered_error"):
            if validator.is_valid(altered):
                raise ValueError(f"schema accepted {name}")
            rejected.append(f"schema.{name}")
        if name in ("wire", "signer", "delegate_writable", "renumbered_error"):
            try:
                compare(expected, altered, name)
            except ValueError:
                rejected.append(f"comparison.{name}")
            else:
                raise ValueError(f"comparison accepted {name}")
    return rejected


def main(directory):
    from jsonschema import Draft7Validator
    from . import check, draft2_runtime

    out = directory / "draft2"
    out.mkdir(exist_ok=True)
    source = check.HERE / "draft2.root"
    if subprocess.check_output(["git", "hash-object", source], text=True).strip() != SOURCE:
        raise ValueError("unexpected Draft 2 fixture")
    data = {}
    for name, blob in BLOBS.items():
        revision = BASE if name == "receipt.json" else check.INPUT_REV
        digest = check.download(f"SrMessiSOL/rootbit-dev/{revision}/protocols/rootbit-abi-1/{name}",
                                out / name, blob)
        data[name] = dict(revision=revision, blob=blob, sha256=digest)
    expected = pilot.read(out / "receipt.json")
    schema = pilot.read(out / "receipt.schema.json")
    Draft7Validator.check_schema(schema)
    validator = Draft7Validator(schema)
    validator.validate(expected)
    inputs = directory / "peer-inputs.json"
    input_data, _ = pilot.read_with_digest(inputs, check.INPUT_HASH)
    check_inputs(expected, input_data)
    rejected = controls(expected, validator, check.compare)

    for mode, ext in (("idl", "json"), ("ts", "mts"), ("so", "so")):
        subprocess.run([sys.executable, "-B", "rootbit.py", source, "--profile", "experimental",
                        "--emit", mode, "-o", out / f"vault.{ext}"], check=True)
    generated = out / "rootbit.json"
    generated.write_bytes(subprocess.check_output(["node", check.HERE / "receipt.mjs",
                                                  out / "vault.mts", out / "vault.json", inputs]))
    paths = {"draft2": generated, "pilot": directory / "rootbit.json"}
    for language, blob in check.RECEIPTS.items():
        peer = directory / f"peer-receipt-{language}.json"
        if subprocess.check_output(["git", "hash-object", peer], text=True).strip() != blob:
            raise ValueError(f"unexpected pinned {language} receipt")
        paths[f"crust_{language}"] = peer
    digests = {}
    for name, path in paths.items():
        receipt, digests[name] = pilot.read_with_digest(path)
        validator.validate(receipt)
        check.compare(expected, receipt, name)
    image = (out / "vault.so").read_bytes()
    provenance = dict(rootbit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                      profile="experimental", source_blob=SOURCE, manifest_sha256=check.MANIFEST,
                      elf_sha256=sha256(image).hexdigest(), solders=version("solders"))
    pilot.write(out / "encoding.json", dict(**provenance, data=data, cases=32,
                inputs_sha256=check.INPUT_HASH, crust_revision=check.CRUST_REV,
                compared_sha256=digests,
                rejected=rejected, jsonschema=version("jsonschema")))
    print(f"Draft 2 matched 32 inputs, both Rootbit clients and both Crust receipts. "
          f"Rejected {len(rejected)} mutations.")
    draft2_runtime.replay(out, image, provenance, pilot.read(out / "runtime-vectors.json"))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
