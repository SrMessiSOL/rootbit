"""Cross product of dispatch, account deserialization and writable failures."""
from itertools import product
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from replay import DIGEST, HERE, PID, Pubkey, account, run, vm
from anchor_assignment import import_assignment


def compare(compiler, puppet):
    binary = Path(puppet).read_bytes()
    if hashlib.sha256(binary).hexdigest() != DIGEST:
        raise ValueError("unexpected Anchor fixture")
    text = import_assignment((HERE / "assignment.rs").read_text(),
                             json.loads((HERE / "assignment.json").read_text()),
                             "set_data", anchor8=True)
    if text.splitlines() != (HERE / "anchor8.root").read_text().splitlines():
        raise AssertionError("translation drift")
    with tempfile.TemporaryDirectory() as tmp:
        source, elf = Path(tmp)/"set.root", Path(tmp)/"set.so"
        source.write_text(text)
        subprocess.run([compiler, "build", source, elf], check=True)
        banks = vm(binary), vm(elf.read_bytes())
    tag = bytes.fromhex("df725b88c54e9999")
    prefix = bytes.fromhex("ce9c3bbc124ff0e8")
    msg = tag + (100).to_bytes(8, "little")
    data = prefix + bytes(8)
    payloads = [b"", tag[:7], bytes(8), bytes(16), tag, msg[:-1], msg, msg+b"x"]
    states = [b"", prefix[:7], bytes(8), bytes(16), prefix, data[:-1], data, data+b"y"]
    import random
    rng = random.Random(5)
    for value in [0, 1, 2**64-1, 2**63] + [rng.getrandbits(64) for _ in range(512)]:
        raw = value.to_bytes(8, "little")
        for bank in banks:
            if run(bank, account(prefix + (77).to_bytes(8, "little")), tag + raw) != (None, account(prefix + raw)):
                raise AssertionError(value)
    print("ordinary writes", 516)
    counts = {}
    for payload, state, owner, writable in product(payloads, states, [PID, Pubkey.default()], [True, False]):
        before = account(state, owner)
        a, b = [run(bank, before, payload, writable) for bank in banks]
        if a != b:
            raise AssertionError((payload, state, owner, writable, a, b))
        key = a[0] or "success"
        counts[key] = counts.get(key, 0) + 1
    print("exact error and account matches", sum(counts.values()), counts)


if __name__ == "__main__":
    compare(*sys.argv[1:])
