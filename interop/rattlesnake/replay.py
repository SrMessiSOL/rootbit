"""Package Rootbit cases for Rattlesnake's show protocol, then check all three VMs."""
from hashlib import sha256
import json
import os
from pathlib import Path
from struct import pack
import subprocess
import sys

from inputs import Account, case, one_region, serialize  # pinned Rattlesnake difftest/
from rb import ir
from rb.compiler import compile_program
from scale.foundation.paired import ACTOR, PAYER, SYSTEM
from solders.account import Account as BankAccount
from solders.instruction import AccountMeta, Instruction
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

PID = bytes([92]) * 32
MAX = (1 << 64) - 1


def digest(data):
    return sha256(data).hexdigest()


def require(ok, why):
    if not ok:
        raise ValueError(why)


def state(number, value, signer=False, fault=""):
    owner = bytes([93]) * 32 if fault == "wrongOwner" else PID
    data = pack("<Q", value) * (2 if fault == "length" else 1)
    return Account(bytes([42 + number]) * 32, owner, lamports=2_000_000, data=data,
                   signer=signer and fault != "unsigned", writable=fault != "readonly")


def vector(label, before, data, code, after=None, raw=None):
    # Build the expected input region from scratch. Hash ALL account metadata,
    # gaps and instruction bytes, not just the result at the first data offset.
    data_at, regions = serialize(before, data, PID)
    expected = before if code else after
    require(expected is not None, "missing success oracle")
    observed = expected if raw is None else raw
    _, expected_regions = serialize(observed, data, PID)
    memory = one_region(expected_regions)[0][2]
    return case(200_000, 32768, data_at, regions), dict(
        label=label, code=code, input_hex=data.hex(), memory_sha256=digest(memory),
        before=[a.data.hex() for a in before], raw=[a.data.hex() for a in observed],
        after=[a.data.hex() for a in expected])


def external(samples):
    indices = [0, 1, 4999, 9999, *range(10000, 10014)]
    require([s["index"] for s in samples] == indices, "incomplete sample")
    for s in samples:
        kind = s["case"]
        before = [] if kind == "missing" else [state(0, MAX, True, kind)]
        code = s["code"]
        require(bool(code) == (s["index"] >= 10000), "unexpected external outcome")
        yield vector(f"{s['index']}-{kind}", before, bytes.fromhex(s["data"]), code,
                     None if code else [state(0, s["expected"], True)])


def local():
    # These checks are independent of the external corpus and compiler diagnostics.
    fees = []
    for fee, request in [(25, 0), (25, 10000), (25, 10001), (25, MAX), (10001, 1)]:
        code = 0 if max(fee, request) <= 10000 else 13
        fees.append(vector(f"{fee}->{request}", [state(0, fee)], pack("<Q", request),
                           code, [state(0, request)]))
    yield "fees", Path("examples/v25/fees.root"), fees
    deposit = []
    for total, amount in [(0, 0), (0, 1), (999999, 1), (999999, 2), (0, MAX)]:
        code = 100 if not amount else 101 if total + amount > 1000000 else 0
        deposit.append(vector(f"{total}+{amount}", [state(0, total, True)], pack("<Q", amount),
                              code, None if code else [state(0, total + amount, True)]))
    yield "deposit", Path("examples/v24/deposit.root"), deposit
    move = []
    for a, b, n in [(7, 2, 3), (7, 2, 7), (7, 2, 0), (7, 2, 8), (7, MAX, 1)]:
        code = 13 if not n else 11 if n > a or b + n > MAX else 0
        # For this default build the debit precedes the checked addition. This
        # is transient memory on failure, never an allowed committed balance.
        partial = [state(0, a - n, True), state(1, b)] if n <= a and b + n > MAX else None
        move.append(vector(f"{a},{b} transfer {n}", [state(0, a, True), state(1, b)],
                           pack("<Q", n), code,
                           None if code else [state(0, a - n, True), state(1, b + n)], partial))
    yield "move", Path("examples/v24/move.root"), move


def signed_state(name, image, row):
    """Separately check transaction commit, substituting the fixture signing key."""
    vm = LiteSVM()
    pid, payer = Pubkey.from_bytes(PID), PAYER.pubkey()
    vm.add_program(pid, image)
    vm.set_account(payer, BankAccount(10**9, b"", SYSTEM))
    signed = name != "fees"
    signers = [PAYER, ACTOR] if signed else [PAYER]
    metas = []
    for i, data in enumerate(row["before"]):
        signer = signed and i == 0
        key = ACTOR.pubkey() if signer else Pubkey.from_bytes(bytes([42+i]) * 32)
        metas.append(AccountMeta(key, signer, True))
        vm.set_account(key, BankAccount(2_000_000, bytes.fromhex(data), pid))
    ix = Instruction(pid, bytes.fromhex(row["input_hex"]), metas)
    tx = Transaction.new_signed_with_payer([ix], payer, signers, vm.latest_blockhash())
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    error = TransactionErrorInstructionError(0, InstructionErrorCustom(row["code"])) if row["code"] else None
    require((result.err() if failed else None) == error, f"{name} {row['label']} error")
    fee = len(signers) * 5000
    meta = result.meta() if failed else result
    require(meta.fee() == fee and vm.get_balance(payer) == 10**9 - fee, "fee mismatch")
    for role, data in zip(metas, row["after"], strict=True):
        require(vm.get_account(role.pubkey) == BankAccount(2_000_000, bytes.fromhex(data), pid),
                f"{name} {row['label']} committed data mismatch")
    row["signed"] = dict(fee=fee, tx_sha256=digest(bytes(tx)), cu=meta.compute_units_consumed())


def packages(folder, revision):
    report = json.loads((folder / "mycelium-replay.json").read_bytes())
    builds = json.loads((folder / "mycelium-candidate.json").read_bytes())
    for item in (builds, report):
        require(item["compiler_commit"] == revision, "candidate checkout mismatch")
    hashes = {row["name"]: row["sha256"] for row in builds["workloads"]}
    names = [row["name"] for row in report["workloads"]]
    require(len(hashes) == len(names) == 48 and set(names) == set(hashes), "workload mismatch")
    for row in report["workloads"]:
        name = row["name"]
        elf = (folder / "elf" / (name + ".so")).read_bytes()
        require(digest(elf) == hashes[name], f"wrong candidate ELF for {name}")
        yield "bench-" + name, elf, list(external(row["vm_samples"]))
    for name, path, vectors in local():
        yield name, compile_program(ir.encode(path.read_text()))[0], vectors


def decode(lines, expected, name):
    require(len(lines) == 1 + 2 * len(expected), f"{name} line count: {lines[0][:150] if lines else 'empty'}")
    header = lines[0].split()
    require(len(header) == 10 and header[0] == header[-1] == "1", f"{name} load failed")
    for i, row in enumerate(expected):
        where = f"{name} {row['label']}"
        answer, memory = lines[2*i + 1:2*i + 3]
        parts = answer.split()
        require(len(parts) == 7 and parts[:3] == ["1", "E", str(row["code"])]
                and parts[4:6] == ["-", "0"], f"{where}: expected {row['code']}, got {answer}")
        require(0 < int(parts[3]) <= 200000, f"{where} invalid CU")
        require(memory.startswith("M ") and digest(bytes.fromhex(memory[2:])) == row["memory_sha256"],
                f"{where}: post-memory mismatch")
        row["answer"] = answer


def controls(lines, expected):
    # These must fail even if all engines make the same mistake.
    for index, replacement in [(1, "1 E 999 1 - 0 0"), (2, "M 00")]:
        bad = lines.copy()
        bad[index] = replacement
        try:
            decode(bad, expected, "negative control")
        except ValueError:
            continue
        raise ValueError("checker accepted a corrupted observation")


def run(corpus, engines, out):
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    programs = []
    runtimes = {"agave": ("agave-run", "0"), "jit": ("agave-run", "1"), "rattle": ("runner", "0")}
    for name, image, cases in packages(corpus, revision):
        require(image[:4] == b"\x7fELF" and image[48:52] == pack("<I", 3), "expected sBPF v3")
        folder = out / name
        folder.mkdir()
        elf, inputs = folder / "program.so", folder / "cases.bin"
        elf.write_bytes(image)
        inputs.write_bytes(b"".join(data for data, _ in cases))
        expected = [row for _, row in cases]
        if name in {"fees", "deposit", "move"}:
            for row in expected:
                signed_state(name, image, row)
        (folder / "expected.json").write_text(json.dumps(expected, indent=2) + "\n")
        outputs = {}
        for mode, (exe, jit) in runtimes.items():
            output = subprocess.check_output([engines / exe, "show", elf, inputs],
                                             env=dict(os.environ, AGAVE_JIT=jit), timeout=45)
            lines = output.decode("ascii").splitlines()
            try:
                decode(lines, expected, name + "/" + mode)
                if outputs:
                    require(lines == outputs["agave"], f"{name} {mode} diverged from Agave")
            except ValueError:
                (folder / f"{mode}.txt").write_bytes(output)
                if outputs:
                    (folder / "reference.txt").write_text("\n".join(outputs["agave"]) + "\n")
                raise
            outputs[mode] = lines
        if not programs:
            controls(outputs["agave"], expected)
        row = dict(name=name, elf_sha256=digest(image), input_sha256=digest(inputs.read_bytes()),
                   loader=outputs["agave"][0], cases=expected)
        programs.append(row)
        print(name, len(expected), "matched")
    rows = [case for p in programs for case in p["cases"]]
    successes = sum(c["code"] == 0 for c in rows)
    result = dict(rootbit=revision, rattlesnake=os.environ["VM_REV"],
                  binaries={exe: digest((engines / exe).read_bytes()) for exe in ("runner", "agave-run")},
                  modes=list(runtimes), accepted=successes, rejected=len(rows)-successes,
                  negative_controls=2, programs=programs)
    require((len(programs), len(rows), successes) == (51, 879, 198), "unexpected coverage")
    require(sum("signed" in c for c in rows) == 15, "missing signed replay")
    (out / "replay.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"{len(programs)} programs / {len(rows)} cases / {successes} accepted / {len(rows)-successes} rejected")
    print("Rattlesnake, Agave interpreter and JIT agree. Two negative controls rejected.")
    print("15 signed LiteSVM account and fee checks passed, including late debit rollback.")


if __name__ == "__main__":
    run(*(Path(x) for x in sys.argv[1:]))
