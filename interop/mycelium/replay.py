"""Check the candidate against the frozen, external Rootbit column and outputs."""
import csv
import gzip
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from struct import pack
import sys

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.message import Message
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError


def replay(rows, op, elf):
    if sha256(elf).hexdigest() != op["sha256"]:
        raise ValueError("Candidate image changed")
    pid, payer, state, other = [Pubkey.from_bytes(bytes([i]) * 32) for i in (92, 81, 42, 93)]
    vm = LiteSVM().with_sigverify(False).with_transaction_history(0)
    vm.airdrop(payer, 2_000_000_000)
    vm.add_program(pid, elf)
    bh = vm.latest_blockhash()
    normal = Account(2_000_000, b"\xff" * 8, pid)
    vm.set_account(state, normal)
    invalid = ["domain"] * 8 + ["short", "missing", "readonly", "unsigned", "wrongOwner", "length"]
    changed = 0
    samples = []
    # SolanaBench labels only accept/reject. These are separate Rootbit ABI expectations.
    codes = dict(short=8, missing=1, readonly=4, unsigned=3, wrongOwner=9, length=6)
    for i in range(10014):
        row = next(rows)
        reject = i >= 10000
        kind = invalid[i - 10000] if reject else str(i)
        if (row["workload"], row["case"], row["expected"] == "reject") != (op["name"], kind, reject):
            raise ValueError(f"Unexpected observation at {op['name']} {i}")
        if kind in ("wrongOwner", "length"):
            vm.set_account(state, Account(2_000_000, b"\xff" * (16 if kind == "length" else 8),
                                          other if kind == "wrongOwner" else pid))
        data = pack("<4Q", *(int(row[k]) for k in ("x", "y", "z", "v")))
        metas = [] if kind == "missing" else [AccountMeta(state, kind != "unsigned", kind != "readonly")]
        ix = Instruction(pid, data[:24] if kind == "short" else data, metas)
        tx = Transaction.new_unsigned(Message.new_with_blockhash([ix], payer, bh))
        r = vm.simulate_transaction(tx)
        if reject != isinstance(r, FailedTransactionMetadata):
            raise ValueError(f"Outcome mismatch at {op['name']} {i}")
        error = codes.get(kind, 13 if reject else 0)
        if reject:
            if r.err() != TransactionErrorInstructionError(0, InstructionErrorCustom(error)):
                raise ValueError(f"Expected code {error} at {op['name']} {i}: {r.err()}")
        else:
            a = dict(r.post_accounts())[state]
            if (a.owner, a.lamports, a.executable, a.data) != (pid, 2_000_000, False, pack("<Q", int(row["expected"]))):
                raise ValueError(f"Wrong post-state at {op['name']} {i}")
        changed += r.meta().compute_units_consumed() != int(row["rootbit_cu"])
        if reject or i in (0, 1, 4999, 9999):
            samples.append(dict(index=i, case=kind, data=bytes(ix.data).hex(), code=error,
                                expected=None if reject else int(row["expected"])))
    return dict(name=op["name"], accepted=10000, rejected=14, cu_differences=changed,
                vm_samples=samples)


source, out = map(Path, sys.argv[1:])
candidate = json.loads((out / "mycelium-candidate.json").read_bytes())
results = []
with gzip.open(source, "rt", newline="") as stream:
    rows = csv.DictReader(stream)
    for op in candidate["workloads"]:
        elf = (out / "elf" / (op["name"] + ".so")).read_bytes()
        results.append(replay(rows, op, elf))
    if len(results) != 48 or next(rows, None) is not None:
        raise ValueError("Unexpected row count")
report = dict(compiler_commit=candidate["compiler_commit"], solders=version("solders"),
              csv_gz_sha256=sha256(source.read_bytes()).hexdigest(),
              accepted=sum(r["accepted"] for r in results), rejected=sum(r["rejected"] for r in results),
              cu_differences=sum(r["cu_differences"] for r in results), workloads=results)
(out / "mycelium-replay.json").write_text(json.dumps(report, indent=2) + "\n")
print("Mycelium candidate LiteSVM:", report["accepted"], "accepted,", report["rejected"],
      "explicit rejections,", report["cu_differences"], "CU differences")
