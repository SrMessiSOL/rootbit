"""Compare the installed vault client's signed bytes to the independent custody bank."""
import argparse
from base64 import b64encode
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.custody.kit import check, verify_wire
from tools.custody.replay import Bank, CASH, SUPPLY


def run(project):
    build, client = project / "build", project / "client"
    image = (build / "program.so").read_bytes()
    manifest = json.loads((build / "manifest.json").read_bytes())
    check(manifest["profile"], "experimental", "shared compiler")
    check(manifest["elf_sha256"], sha256(image).hexdigest(), "vault ELF")
    check([row["tag"] for row in manifest["handlers"]], [0, 1, 3], "selectors")
    for row in manifest["handlers"]:
        for suffix, field in (("ts", "typescript_sha256"), ("idl", "abi_sha256")):
            path = build / f"{row['tag']}.{suffix}"
            check(sha256(path.read_bytes()).hexdigest(), row[field], path.name)

    def node(*args, data=None):
        output = subprocess.check_output(["node", "demo.ts", *args], cwd=client, timeout=45,
                                         input=None if data is None else json.dumps(data).encode())
        return json.loads(output)

    def sign(request):
        # Only the blockhash was sent to Node. The bank independently specifies
        # selectors, accounts, privileges, amounts, signers and exact wire data.
        row = next(wires)
        check(row["label"], request["case"], "transaction order")
        raw, _ = verify_wire(request, row)
        return raw

    bank = Bank("vault", image, sign, order=7)
    rows = node("--wire", str(bank.vm.latest_blockhash()))
    wires = iter(rows)
    call, create = bank.call, bank.create
    snapshots, balances = [], []
    # The last instruction must fail at the exact index below. Bank.send also
    # compares inner calls, complete account bytes, token supply and both rents.
    cases = [
        ("insufficient funds", [create(), call("open", SUPPLY + 1)], 1, None),
        ("deposit", [create(), call("open", 100)], None, 100),
        ("partial withdrawal", [call("pay", 25)], None, 75),
        ("overdraw", [call("pay", 76)], 7004, 75),
        ("missing maker", [call("pay", 1, unsigned=True)], 3, 75),
        ("rollback", [call("pay", 15), call("pay", 61)], 7004, 75),
        ("drain", [call("pay", 75)], None, 0),
        ("close", [call("close", 0)], None, None),
    ]
    check(len(rows), len(cases), "transaction count")
    for label, steps, error, remaining in cases:
        bank.send(label, *steps, error=error)
        receipt = bank.cases[-1]
        check(receipt["remaining"], None if remaining is None else str(remaining), label)
        state = bank.vm.get_account(bank.state)
        if remaining is None:
            check(state, None, "unallocated state")
            check(bank.vm.get_account(bank.custody), None, "unallocated token account")
            check(receipt["maker_lamports"], CASH, "maker recovered both rents")
        else:
            snapshots.append(dict(address=str(bank.state), owner=str(state.owner),
                                  data=b64encode(state.data).decode()))
            balances.append(str(remaining))
        print(f"{label} | status {error or 0} | remaining {receipt['remaining']} | fee {receipt['fee']}")

    check(node("--read", data=snapshots), balances, "generated decoder on committed state")
    package = json.loads((client / "node_modules/@solana/kit/package.json").read_bytes())
    passed = sum(case["error"] is None for case in bank.cases)
    return dict(profile=manifest["profile"], elf_sha256=manifest["elf_sha256"], elf_bytes=len(image),
                index_sha256=sha256((build / "index.ts").read_bytes()).hexdigest(),
                solders=version("solders"), kit=package["version"], program=str(bank.pid),
                state=str(bank.state), custody=str(bank.custody),
                state_rent=bank.state_rent, ata_rent=bank.ata_rent,
                accepted=passed, rejected=len(cases) - passed, decoded_balances=balances,
                cases=bank.cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    report = run(args.project.resolve())
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    print(f"LiteSVM checked {len(report['cases'])} Kit transactions on {report['elf_sha256']}")


if __name__ == "__main__":
    main()
