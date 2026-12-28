"""Run every on-chain implementation from the pinned Foundation tree, separately from Rootbit parity."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
from struct import pack
import sys

from .build import build
from .catalog import catalog, COMMIT


GROUPS = {"core": {"native", "pinocchio"}, "anchor": {"anchor"}, "asm": {"asm"}}
SHORT_INPUT_TRAP = "basics/processing-instructions/pinocchio/program"


def expected_probe(row):
    """Initial observations at dbda107, scoped to the no-account probes."""
    if row["topic"] == "basics/hello-solana":
        return "accepted"
    if row["path"] == SHORT_INPUT_TRAP:
        return "vm-failure"
    return "rejected"


def probe_data(row, source):
    """No application accounts. Use and label a single initial instruction prefix."""
    address = None
    data = b"\0"
    if row["framework"] != "asm":
        code = (source / row["source"]).read_text(encoding="utf8")
        declared = re.search(r'declare_id!\s*\(\s*"([1-9A-HJ-NP-Za-km-z]{32,44})"', code)
        if declared:
            address = declared[1]
        if row["framework"] == "anchor":
            handler = re.search(r'pub\s+fn\s+(\w+)\s*(?:<[^>]*>)?\s*\(\s*\w+\s*:\s*Context\s*<', code)
            if handler:
                data = sha256(("global:" + handler[1]).encode()).digest()[:8]
    return address, data


def replay(image, address, data, *, payer_meta=False):
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import TransactionErrorInstructionError

    program = Pubkey.from_string(address) if address else Pubkey.from_bytes(bytes([91]) * 32)
    payer = Keypair.from_seed(bytes([67]) * 32)
    vm = LiteSVM()
    vm.add_program(program, image)
    initial = vm.get_account(program)
    if initial is None or not initial.executable:
        raise ValueError("VM did not install executable")
    vm.airdrop(payer.pubkey(), 10**9)
    payer_before = vm.get_account(payer.pubkey()) if payer_meta else None
    accounts = [AccountMeta(payer.pubkey(), True, True)] if payer_meta else []
    tx = Transaction.new_signed_with_payer([Instruction(program, data, accounts)], payer.pubkey(),
                                            [payer], vm.latest_blockhash())
    receipt = vm.send_transaction(tx)
    failed = isinstance(receipt, FailedTransactionMetadata)
    meta = receipt.meta() if failed else receipt
    error = receipt.err() if failed else None
    if failed and not isinstance(error, TransactionErrorInstructionError):
        raise ValueError(f"transaction did not reach instruction: {error}")
    cu = meta.compute_units_consumed()
    if (cu <= 0 or not any(f"Program {program} invoke" in line for line in meta.logs())
            or vm.get_account(program) != initial or vm.get_balance(payer.pubkey()) != 10**9 - meta.fee()):
        raise ValueError(f"unconfirmed execution or unexpected account effect: {error}")
    if payer_meta:
        payer_after = vm.get_account(payer.pubkey())
        if payer_before is None or payer_after is None:
            raise ValueError("missing fee payer")
        from solders.account import Account
        expected = Account(payer_before.lamports-meta.fee(), payer_before.data, payer_before.owner,
                           payer_before.executable, payer_before.rent_epoch)
        if payer_after != expected:
            raise ValueError("unexpected payer effect")
    outcome = "accepted" if not failed else "rejected"
    if failed and any(tag in str(error) for tag in ("ProgramFailedToComplete", "ProgramFailedToCompile",
                                                    "ComputationalBudgetExceeded")):
        outcome = "vm-failure"
    return dict(outcome=outcome, error=str(error) if failed else None, cu=cu, fee=meta.fee(), logs=meta.logs(),
                program_id=str(program), input_hex=data.hex(), tx_sha256=sha256(bytes(tx)).hexdigest())


def repeat(image, address, data, *, payer_meta=False):
    result = replay(image, address, data, payer_meta=payer_meta)
    if replay(image, address, data, payer_meta=payer_meta) != result:
        raise ValueError("repeat execution differed in fresh banks")
    return result


def park_input(framework, height):
    name = b"Rootbit!"
    body = name + pack("<I", height)
    if framework == "pinocchio":
        return body
    # Borsh strings have a u32 length. Anchor also needs a discriminator.
    prefix = sha256(b"global:go_to_park").digest()[:8] if framework == "anchor" else b""
    return prefix + pack("<I", len(name)) + body


def check(row, source, image):
    address, data = probe_data(row, source)
    result = repeat(image, address, data)
    valid = []
    if row["topic"] == "basics/processing-instructions":
        for height, message in ((5, "NOT tall enough"), (6, "Congratulations")):
            test = repeat(image, address, park_input(row["framework"], height))
            if test["outcome"] != "accepted" or not any(message in line for line in test["logs"]):
                raise ValueError(f"incorrect processing-instructions result at height {height}: {test}")
            valid.append(test)
    return dict(result, additional=valid, elf_bytes=len(image), elf_sha256=sha256(image).hexdigest())


def save(out, rows):
    counts = dict(sorted(Counter(r["outcome"] for r in rows).items()))
    body = dict(commit=COMMIT, counts=counts, rows=rows)
    (out / "foundation.json").write_text(json.dumps(body, indent=2) + "\n", encoding="utf8")
    url = f"https://github.com/solana-foundation/program-examples/tree/{COMMIT}"
    lines = [f"### [Solana Foundation]({url}) · {len(rows)} upstream programs", "",
             "One signed instruction prefix with no application accounts, repeated in fresh LiteSVM banks. "
             "Counts are per ELF. Rejections and VM failures are recorded separately. "
             "This checks reproducibility of the original program under this input only. "
             "Additional processing-instructions inputs exercise both sides of the height rule. "
             "Rootbit comparisons have a separate report.", "",
             ", ".join(f"{k} {v}" for k, v in counts.items()), "",
             "| Upstream source | Bytes | Expected | Probe | Probe CU | Extra valid inputs |",
             "| --- | ---: | --- | --- | ---: | ---: |"]
    for r in rows:
        lines.append(f"| [{r['path']}]({url}/{r['path']}) | {r.get('elf_bytes', '-')} | "
                     f"{r['expected']} | {r['outcome']} | {r.get('cu', '-')} | {len(r.get('additional', []))} |")
    (out / "foundation.md").write_text("\n".join(lines) + "\n", encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--elf-dir", required=True, type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--group", choices=GROUPS)
    args = parser.parse_args()
    source = args.source.resolve()
    inventory = catalog(source)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    errors = []
    rows = []
    for row in inventory:
        if args.group and row["framework"] not in GROUPS[args.group]:
            continue
        path = row["path"]
        elf = args.elf_dir.resolve() / (path + ".so")
        log = out / "logs" / (path + ".log")
        try:
            if args.build:
                build(row, source, elf, log)
            result = check(row, source, elf.read_bytes())
        except Exception as exc:
            result = dict(outcome="blocked", detail=str(exc))
            print(f"Failed {path}: {exc}", file=sys.stderr)
            if log.is_file():
                print(log.read_text(encoding="utf8", errors="replace")[-1600:], file=sys.stderr)
        expected = expected_probe(row)
        if expected != result["outcome"]:
            errors.append(path)
            print(f"Expected {expected} at {path}, got {result['outcome']}", file=sys.stderr)
        rows.append(dict(row, expected=expected, **result))
        print(path, result["outcome"], result.get("cu", "-"), flush=True)
    if not rows:
        raise ValueError("empty Foundation group")
    save(out, rows)
    if errors:
        raise SystemExit(f"Incomplete Foundation run: {errors}")


if __name__ == "__main__":
    main()
