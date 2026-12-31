"""Export the 35 runtime vectors and compare a pinned data-only peer receipt."""
import argparse
from base64 import b64decode
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re

SCHEMA = "rootbit-crust-runtime-v1"
OUTCOMES = ("error", "failed_instruction", "fee", "inner_calls",
            "rolled_back_prior_instruction", "final_accounts")


def canonical(value):
    # Python equality alone conflates false and 0, and true and 1.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def write(path, obj):
    path.write_bytes((canonical(obj) + "\n").encode("utf-8"))


def read_with_digest(path, expected_sha256=None):
    def unique(pairs):
        entry = dict(pairs)
        if len(entry) != len(pairs):
            raise ValueError(f"duplicate key in {path.name}")
        return entry
    with path.open("rb") as stream:
        raw = stream.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("oversized pilot JSON")
    digest = sha256(raw).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"SHA-256 mismatch for {path.name}")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique), digest


def read(path):
    return read_with_digest(path)[0]


def reference(directory):
    """Bind the local receipt to its exact exported test vectors and ELF."""
    inputs = directory / "pilot-inputs.json"
    vectors, inputs_sha256 = read_with_digest(inputs)
    receipt = read(directory / "runtime-rootbit.json")
    digest = sha256((directory / "vault.so").read_bytes()).hexdigest()
    if (receipt["producer"] != "rootbit" or receipt["schema"] != SCHEMA
            or vectors["schema"] != SCHEMA or len(vectors["cases"]) != 35
            or receipt["inputs_sha256"] != inputs_sha256
            or vectors["elf_sha256"] != digest or receipt["elf_sha256"] != digest):
        raise ValueError("incorrect local pilot bundle")
    for i, (vector, row) in enumerate(zip(vectors["cases"], receipt["cases"], strict=True)):
        tx_hash = sha256(b64decode(vector["signed_tx_b64"], validate=True)).hexdigest()
        if (type(vector["id"]) is not int or type(row["id"]) is not int
                or vector["id"] != i or row["id"] != i
                or tx_hash != vector["transaction_sha256"] or tx_hash != row["transaction_sha256"]):
            raise ValueError(f"case {i} identity mismatch")
    return vectors, receipt


def compare(local, peer, revision):
    """Only the peer project and its separately pinned revision may differ."""
    if not re.fullmatch("[0-9a-f]{40}", revision) or revision == local["revision"]:
        raise ValueError("expected a separate full Crust revision")
    expected = dict(local, producer="crust", revision=revision)
    if canonical(expected) == canonical(peer):
        return
    if isinstance(peer, dict) and isinstance(peer.get("cases"), list):
        for i, (left, right) in enumerate(zip(local["cases"], peer["cases"])):
            if canonical(left) != canonical(right):
                raise ValueError(f"runtime receipt mismatch at case {i}")
    raise ValueError("receipt provenance, fields, digests or case count differ")


def controls(receipt):
    """Synthetic negative controls never count as an independent peer result."""
    revision = "1" * 40 if receipt["revision"] != "1" * 40 else "2" * 40
    clean = dict(receipt, producer="crust", revision=revision)
    compare(receipt, clean, revision)
    failures = []
    for name in ("self", "order", "missing", "duplicate", "transaction", "initial", "elf",
                 "error", "index", "fee", "inner", "rollback", "bystander", "type"):
        peer = deepcopy(clean)
        rows = peer["cases"]
        last = rows[-1]
        if name == "self":
            peer = receipt
        elif name == "order":
            rows.reverse()
        elif name == "missing":
            rows.pop()
        elif name == "duplicate":
            rows[1] = rows[0]
        elif name == "transaction":
            last["transaction_sha256"] = ""
        elif name == "initial":
            peer["inputs_sha256"] = ""
        elif name == "elf":
            peer["elf_sha256"] = ""
        elif name == "error":
            last["error"] = 16
        elif name == "index":
            last["failed_instruction"] = 0
        elif name == "fee":
            last["fee"] += 1
        elif name == "inner":
            last["inner_calls"] += 1
        elif name == "rollback":
            last["rolled_back_prior_instruction"] = False
        elif name == "bystander":
            last["final_accounts"][-1]["lamports"] = "0"
        else:
            last["rolled_back_prior_instruction"] = 1
        try:
            compare(receipt, peer, revision)
        except ValueError:
            failures.append(name)
        else:
            raise ValueError(f"accepted altered runtime receipt ({name})")
    return failures


def export(directory, vectors, report):
    from .runtime import PROGRAM, replay_export

    inputs = directory / "pilot-inputs.json"
    write(inputs, dict(schema=SCHEMA, program_id=str(PROGRAM), vm="LiteSVM",
                       solders=report["solders"], profile=report["profile"],
                       elf_sha256=report["elf_sha256"], abi_sha256=report["manifest_sha256"],
                       peer_inputs_sha256=report["inputs_sha256"], cases=vectors))
    rows = [dict(id=vec["id"], transaction_sha256=vec["transaction_sha256"],
                 **{k: outcome[k] for k in OUTCOMES})
            for vec, outcome in zip(vectors, report["rootbit_signed_replay"], strict=True)]
    write(directory / "runtime-rootbit.json",
          dict(schema=SCHEMA, producer="rootbit", revision=report["rootbit"],
               inputs_sha256=sha256(inputs.read_bytes()).hexdigest(),
               elf_sha256=report["elf_sha256"], cases=rows))
    exported, receipt = reference(directory)
    image = (directory / "vault.so").read_bytes()
    for vector, row in zip(exported["cases"], receipt["cases"], strict=True):
        replay_export(image, vector, row)
    rejected = controls(receipt)
    print(f"35 exported transactions replayed. Rejected {len(rejected)} altered receipts.")
    print(f"Pilot inputs SHA-256 {receipt['inputs_sha256']}")
    print(f"Pilot ELF SHA-256 {receipt['elf_sha256']}")
    print("Crust runtime receipt pending")
    return dict(inputs_sha256=receipt["inputs_sha256"], exact_wire_replays=len(rows),
                rejected_controls=rejected, crust_runtime="pending")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path, help="trusted Rootbit artifact directory")
    cli.add_argument("peer", type=Path, help="Crust runtime JSON receipt")
    cli.add_argument("--peer-revision", required=True)
    cli.add_argument("--peer-sha256", help="independently recorded digest of the raw Crust JSON")
    args = cli.parse_args()
    _, receipt = reference(args.directory)
    peer, digest = read_with_digest(args.peer, args.peer_sha256)
    compare(receipt, peer, args.peer_revision)
    print(f"35/35 matching receipt rows for Crust {args.peer_revision}")
    print(f"Peer receipt SHA-256 {digest} ({'pinned' if args.peer_sha256 else 'unverified'})")


if __name__ == "__main__":
    main()
