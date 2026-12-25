"""Signed replay of the existing suite. Run from repository root."""
import argparse
import csv
import hashlib
import itertools
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.transaction_status import InstructionErrorCustom
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb import ir
from rb.compiler import compile_program


def rust_check(groups):
    # Use the original Rust formulas without changing their visibility.
    source = ""
    for group, rows in groups.items():
        src = (Path("suite/src") / group / "math.rs").resolve().as_posix()
        source += f'mod {group} {{ include!(r#"{src}"#); pub fn check() {{\n'
        for op, _, x, y, z, value, expected in rows:
            source += f"assert_eq!(evaluate({op},{x},{y},{z},{value}), Some({expected}));\n"
        source += "assert_eq!(evaluate(4,1,1,1,1), None); } }\n"
    source += "fn main() {" + "".join(f"{g}::check();" for g in groups) + "}"
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "check.exe"
        subprocess.run(["rustc", "-A", "unused_parens", "-o", exe, "-"], input=source, text=True, check=True)
        subprocess.run([exe], check=True)


def artifacts(group, external):
    src = (Path("suite/src") / group / "program.root").read_text()
    for wide in (False, True):
        adapted = src
        if wide:
            adapted = src.replace("tag:u8", "tag:u64").replace("account cell mut", "account cell signer mut")
        for opt in (False, True):
            name = f"rootbit-{40 if wide else 33}-{'opt' if opt else 'plain'}"
            yield name, wide, compile_program(ir.encode(adapted), opt)[0]
    if external:
        hashes = dict(line.split()[::-1] for line in Path("compare/inputs.sha256").read_text().splitlines())
        for impl in ("lean", "rattle"):
            path = f"bin/{impl}/{group}.so"
            elf = (external / path).read_bytes()
            if hashlib.sha256(elf).hexdigest() != hashes[path]:
                raise ValueError(f"Unexpected artifact: {path}")
            yield impl, impl == "rattle", elf


def replay(elf, wide, rows):
    vm = LiteSVM()
    pid, payer, state = Pubkey.new_unique(), Keypair(), Keypair()
    vm.add_program(pid, elf)
    vm.set_account(payer.pubkey(), Account(10**9, b"", Pubkey.default()))
    key = state.pubkey()
    # One valid wire format per backend. Invalid opcode has no expected numeric error across ABIs.
    code = None
    for op, _, x, y, z, value, expected in [*rows, (4, 0, 1, 1, 1, 1, None)]:
        vm.expire_blockhash()
        before = Account(10**7, struct.pack("<QQ", 42, value), pid)
        vm.set_account(key, before)
        data = struct.pack("<5Q" if wide else "<B4Q", 1, op, x, y, z)
        ix = Instruction(pid, data, [AccountMeta(key, wide, True)])
        tx = Transaction.new_signed_with_payer(
            [ix], payer.pubkey(), [payer, state] if wide else [payer], vm.latest_blockhash())
        result = vm.send_transaction(tx)
        failed = isinstance(result, FailedTransactionMetadata)
        if failed != (expected is None):
            raise ValueError((op, x, y, z, value, str(result)))
        if failed and not isinstance(getattr(result.err(), "err", None), InstructionErrorCustom):
            raise ValueError(f"Expected program rejection, got {result.err()}")
        if failed:
            code = result.err().err.code
        after = before if failed else Account(10**7, struct.pack("<QQ", 42, expected), pid)
        if vm.get_account(key) != after:
            raise ValueError((op, x, y, z, value, "state mismatch"))
    return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--external", type=Path, help="replay bundle containing bin/{lean,rattle}/*.so")
    args = parser.parse_args()
    groups = {}
    with open("suite/vectors.csv", newline="") as f:
        for group, name, *numbers in csv.reader(f):
            groups.setdefault(group, []).append(tuple(map(int, numbers)))
    if len(groups) != 8 or any(sorted((r[0], r[1]) for r in rows) != list(
            itertools.product(range(4), range(7))) for rows in groups.values()):
        raise ValueError("expected eight groups with four operations and seven vectors each")
    rust_check(groups)
    print("Rust host formulas: 224 accepted, 8 rejected", file=sys.stderr)
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(["group", "implementation", "elf_sha256", "accepted", "rejected"])
    for group, rows in groups.items():
        for name, wide, elf in artifacts(group, args.external):
            replay(elf, wide, rows)
            output.writerow([group, name, hashlib.sha256(elf).hexdigest(), len(rows), 1])
    if not args.external:
        print("Lean and Rattle NOT executed. Supply --external to require both.", file=sys.stderr)


if __name__ == "__main__":
    main()
