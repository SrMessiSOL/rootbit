"""Run the pinned main counter ELF on signed, local LiteSVM transactions."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
import r0

PIN = "8a33accdb242aab72a2aae4d046e4ac0c8204e70"
PID = Pubkey.from_bytes(bytes([4])*32)
OTHER = Pubkey.from_bytes(bytes([3])*32)


def build(root, source=None):
    with tempfile.TemporaryDirectory() as tmp:
        package = Path(tmp) / "snapshot"
        pins = json.loads(Path(__file__).with_name("sources.json").read_text("utf8"))
        for name, digest in pins.items():
            raw = (Path(root) / name).read_text("utf8").encode()
            if hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("main input differs: " + name)
            dst = package / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(raw)
        out = Path(tmp) / "counter.so"
        entry = "rb/templates/counter.root"
        if source is not None:
            entry = "case.root"
            (package / entry).write_bytes(source.encode("utf8"))
        subprocess.run([sys.executable, "-E", "-s", "-B", "rootbit.py", entry,
                        "-o", out], cwd=package, check=True, stdout=sys.stderr)
        return out.read_bytes()


def replay(binary, c, program=None):
    payer, state = Keypair(), Keypair()
    keys = {"S": state.pubkey(), "B": OTHER}
    vm = LiteSVM()
    vm.add_program(PID, binary)
    vm.set_account(payer.pubkey(), Account(10**9, b"", Pubkey.default()))
    vm.set_account(OTHER, Account(10**7, b"", Pubkey.default()))
    owner = PID if c["initial"]["owner"] == "P" else OTHER
    original = Account(10**7, bytes.fromhex(c["initial"]["data"]), owner)
    vm.set_account(keys["S"], original)
    instructions = []
    flags = set()
    for ix in c["tx"]:
        rights = (frozenset(ix["signer"]), frozenset(ix["writable"]))
        flags.add(rights)
        metas = [AccountMeta(keys[k], k in rights[0], k in rights[1]) for k in ix["roles"]]
        instructions.append(Instruction(PID, bytes.fromhex(ix["data"]), metas))
    if len(flags) != 1 or not rights[0] <= {"S"}:
        raise ValueError("adapter requires consistent privileges and S as sole possible role signer")
    signers = [payer, state] if rights[0] else [payer]
    tx = Transaction.new_signed_with_payer(instructions, payer.pubkey(), signers, vm.latest_blockhash())
    receipt = vm.send_transaction(tx)
    index, status = None, 0
    if isinstance(receipt, FailedTransactionMetadata):
        err = json.loads(receipt.err().to_json())
        if not isinstance(err, list) or len(err) != 2 or not all(type(x) is int for x in err):
            raise ValueError(("unmapped runtime error", err))
        index, status = err
    after = vm.get_account(keys["S"])
    if after != Account(original.lamports, after.data, original.owner):
        raise AssertionError("unexpected account metadata")
    result = r0.run(c) if program is None else r0.evaluate(None, c["initial"], c["tx"], program=program)
    observed = [index, status, after.data.hex()]
    expected = [result["index"], result["status"], result["data"]]
    return dict(id=c["id"], observed=observed, model=expected, match=observed == expected)


def main(root, corpus):
    binary = build(root)
    cases = r0.load(Path(corpus).read_text("utf8"))
    rows = [replay(binary, c) for c in cases if c["profile"] == "main-counter"]
    # Additional post-design boundary inputs, separate from the frozen corpus.
    boundary = []
    upper = 2**64 - 1
    grid = [0, 1, 2, 2**32-1, 2**32, 2**63, upper-1, upper]
    def le(n):
        return n.to_bytes(8, "little").hex()
    for v in grid:
        for n in grid:
            c = dict(id=f"grid-{v}-{n}", profile="main-counter",
                     initial=dict(owner="P", data=le(v)),
                     tx=[dict(roles=["S"], signer=["S"], writable=["S"], data=le(n))])
            row = replay(binary, c)
            code = 13 if not n else 11 if n > upper-v else 0
            row["match"] &= row["observed"] == [0 if code else None, code, le(v if code else v+n)]
            boundary.append(row)
    if not rows:
        raise ValueError("no comparable cases")
    report = dict(target=PIN, elf_sha256=hashlib.sha256(binary).hexdigest(),
                  elf_bytes=len(binary), rows=rows, grid=boundary)
    print(json.dumps(report, indent=2))
    if not all(row["match"] for row in rows + boundary):
        raise SystemExit(1)


if __name__ == "__main__":
    main(*sys.argv[1:])
