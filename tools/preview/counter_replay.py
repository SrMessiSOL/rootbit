"""Replay the installed CLI's counter ELF in LiteSVM, without importing Rootbit."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import platform
from struct import pack

from solders.account import Account
from solders.instruction import AccountMeta, Instruction
from solders.keypair import Keypair
from solders.litesvm import LiteSVM
from solders.pubkey import Pubkey
from solders.transaction import Transaction
from solders.transaction_metadata import FailedTransactionMetadata
from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError


MAX = (1 << 64) - 1
# name, initial value, increments, state signer, first failure (index, code), final value
CASES = (
    ("increment", 41, (1,), True, None, 42),
    ("zero", 41, (0,), True, (0, 13), 41),
    ("missing_signature", 41, (1,), False, (0, 3), 41),
    ("overflow", MAX, (1,), True, (0, 11), MAX),
    # The second increment fits against 41. It overflows only after 41 becomes
    # 42, so an error at index 1 witnesses the first write before rollback.
    ("rollback", 41, (1, MAX - 41), True, (1, 11), 41),
)


def exercise(image, name, initial, increments, signed, failure, final):
    # Public deterministic fixtures for disposable local VMs only.
    payer = Keypair.from_seed(bytes([33]) * 32)
    state = Keypair.from_seed(bytes([34]) * 32)
    program = Pubkey.from_bytes(bytes([35]) * 32)
    vm = LiteSVM()
    vm.add_program(program, image)
    program_before = vm.get_account(program)
    vm.set_account(payer.pubkey(), Account(10**9, b"", Pubkey.default()))
    vm.set_account(state.pubkey(), Account(10**8, pack("<Q", initial), program))

    # Encode the ABI independently of the compiler and generated clients.
    accounts = [AccountMeta(state.pubkey(), signed, True)]
    payloads = [pack("<Q", amount) for amount in increments]
    instructions = [Instruction(program, data, accounts) for data in payloads]
    signers = [payer, state] if signed else [payer]
    tx = Transaction.new_signed_with_payer(
        instructions, payer.pubkey(), signers, vm.latest_blockhash()
    )
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    observed = result.err() if failed else None
    expected = None if failure is None else TransactionErrorInstructionError(
        failure[0], InstructionErrorCustom(failure[1])
    )
    if observed != expected:
        raise ValueError(f"{name} expected {expected}, got {observed}")
    meta = result.meta() if failed else result
    if any(meta.inner_instructions()):
        raise ValueError(f"{name} made an unexpected inner call")
    fee = 5_000 * len(signers)
    if meta.fee() != fee or vm.get_account(payer.pubkey()) != Account(10**9 - fee, b"", Pubkey.default()):
        raise ValueError(f"{name} charged an unexpected fee or changed the payer")
    if vm.get_account(program) != program_before:
        raise ValueError(f"{name} changed the program account")
    after = vm.get_account(state.pubkey())
    if after != Account(10**8, pack("<Q", final), program):
        raise ValueError(f"{name} expected a committed counter value of {final} with unchanged metadata")
    return {
        "name": name,
        "before": str(initial),
        "increments": [str(amount) for amount in increments],
        "instruction_hex": [data.hex() for data in payloads],
        "state_signed": signed,
        "status": failure[1] if failure else 0,
        "failed_instruction": failure[0] if failure else None,
        "after": str(int.from_bytes(after.data, "little")),
        "state_hex": after.data.hex(),
        "fee_lamports": meta.fee(),
        "compute_units": meta.compute_units_consumed(),
        "transaction_sha256": sha256(bytes(tx)).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    if args.elf.resolve() == args.report.resolve():
        parser.error("choose a report path separate from the ELF")
    image = args.elf.read_bytes()
    cases = [exercise(image, *case) for case in CASES]
    report = {
        "elf_sha256": sha256(image).hexdigest(),
        "elf_bytes": len(image),
        "solders": version("solders"),
        "python": platform.python_version(),
        "cases": cases,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"LiteSVM replayed {len(cases)} signed transactions on {report['elf_sha256']}")
    for row in cases:
        print(f"{row['name']}  {row['before']} -> {row['after']}  status {row['status']}  "
              f"fee {row['fee_lamports']} lamports  CU {row['compute_units']}")


if __name__ == "__main__":
    main()
