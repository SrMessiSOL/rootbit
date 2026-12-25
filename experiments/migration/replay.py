"""Replay the two public fixtures in local LiteSVM."""
import hashlib
import json
from anchor_assignment import import_assignment
import random
import struct
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata

HERE = Path(__file__).resolve().parent
PID = Pubkey.from_string("Fg6PaFpoGXkYsidMpWTK6W2BeZ7FEfcYkg476zPFsLnS")
STATE = Pubkey.from_bytes(bytes([32]) * 32)
PAYER = Keypair()
DIGEST = "d8244cb861b6a36e88594ce887e0d195be217cc84fc962183e443c5a1e136ecf"


def vm(binary):
    bank = LiteSVM().with_transaction_history(0)
    bank.add_program(PID, binary)
    bank.set_account(PAYER.pubkey(), Account(10**9, b"", Pubkey.default()))
    return bank


def run(bank, before, payload, writable=True):
    bank.set_account(STATE, before)
    ix = Instruction(PID, payload, [AccountMeta(STATE, False, writable)])
    tx = Transaction.new_signed_with_payer([ix], PAYER.pubkey(), [PAYER], bank.latest_blockhash())
    result = bank.send_transaction(tx)
    after = bank.get_account(STATE)
    error = None
    if isinstance(result, FailedTransactionMetadata):
        error = result.err().to_json()
        if before != after:
            raise AssertionError(("failed transaction changed state", error))
    return error, after


def account(data, owner=PID):
    return Account(10**7, data, owner)


def counter(bank, folder):
    exe = folder / ("native.exe" if sys.platform == "win32" else "native")
    subprocess.run(["rustc", "--edition=2024", HERE / "native.rs", "-o", exe], check=True)
    rng = random.Random(51)
    rows = [(33, 1, 65535, 2, 1), (1, 2**64-1, 0, 1, 0), (5, 0, 0, 2**64-1, 65535)]
    rows.extend(tuple(rng.getrandbits(n) for n in (8, 64, 16, 64, 16)) for _ in range(512))
    stdin = "".join(" ".join(map(str, r)) + "\n" for r in rows)
    lines = subprocess.check_output([exe], text=True, input=stdin).splitlines()
    counts = Counter()
    for row, expected in zip(rows, lines, strict=True):
        marker, value, updates, delta, steps = row
        before = account(struct.pack("<BQH", marker, value, updates))
        err, after = run(bank, before, struct.pack("<QH", delta, steps))
        rejected = expected == "reject"
        want = before if rejected else account(struct.pack("<BQH", *map(int, expected.split())))
        if (err is not None) != rejected or after != want:
            raise AssertionError((row, expected, err, after))
        counts[err or "success"] += 1
    if counts != {"[0,1]": 390, "success": 125}:
        raise AssertionError(counts)
    print("counter", dict(counts))


def assignment(banks):
    tag = bytes.fromhex("df725b88c54e9999")
    data = bytes.fromhex("ce9c3bbc124ff0e8") + struct.pack("<Q", 77)
    rng = random.Random(5)
    values = [0, 1, 2**64-1, 2**63] + [rng.getrandbits(64) for _ in range(512)]
    for value in values:
        raw = struct.pack("<Q", value)
        for bank in banks:
            result = run(bank, account(data), tag + raw)
            if result != (None, account(data[:8] + raw)):
                raise AssertionError((value, result))
    print("assignment", len(values), "success")
    msg = tag + struct.pack("<Q", 100)
    codes = [102, 2000, 3007, 3002, 101, None, None]
    cases = [
        ("short input", (account(data), msg[:-1])),
        ("read only", (account(data), msg, False)),
        ("owner", (account(data, Pubkey.default()), msg)),
        ("account prefix", (account(bytes(16)), msg)),
        ("instruction prefix", (account(data), bytes(8) + msg[8:])),
        ("extra input", (account(data), msg + b"A")),
        ("extra account", (account(data + b"A"), msg)),
    ]
    for (name, args), code in zip(cases, codes, strict=True):
        results = [run(b, *args) for b in banks]
        before = args[0]
        if code is not None:
            expected = [(f"[0,{code}]", before), ("[0,1]", before), ("[0,1]", before)]
        else:
            updated = account(data[:8] + msg[8:] + bytes(before.data)[16:])
            expected = [(None, updated), ("[0,1]", before), (None, updated)]
        if results != expected:
            raise AssertionError((name, results, expected))
        print(name, [r[0] for r in results], [r[1] == results[0][1] for r in results])


def main(compiler, puppet):
    binary = Path(puppet).read_bytes()
    if hashlib.sha256(binary).hexdigest() != DIGEST:
        raise ValueError("unexpected Anchor fixture")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)

        def build(name, trailing=False):
            source = HERE / (name + ".root")
            if trailing:
                text = import_assignment(
                    (HERE / "assignment.rs").read_text(),
                    json.loads((HERE / "assignment.json").read_text()),
                    "set_data", trailing=True,
                )
                source = folder / "compatible.root"
                source.write_text(text)
            elf = folder / (name + ".so")
            subprocess.run([compiler, "build", source, elf], check=True)
            return vm(elf.read_bytes())

        counter(build("counter"), folder)
        assignment([vm(binary), build("set_data"), build("set_data", True)])


if __name__ == "__main__":
    main(*sys.argv[1:])
