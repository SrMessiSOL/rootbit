"""One signed transaction in a fresh bank, using only synthetic fixture keys."""
from hashlib import sha256
import re

from .language import SIZES, check


def _pack(label, layout, values, size, base=0, *, decimal):
    check(type(values) is dict and values.keys() == layout.keys(),
          f"{label}: expected exactly the declared fields")
    data = bytearray(size)
    for name, (offset, kind) in layout.items():
        check(kind in ("u8", "u64") and "__rbi_" not in name and "__rb17" not in name,
              f"{label}: expected scalar u8 or u64 fields")
        width = SIZES[kind]
        value = values[name]
        if decimal:
            check(type(value) is str and re.fullmatch(r"0|[1-9][0-9]{0,19}", value) is not None,
                  f"{label}.{name}: expected canonical unsigned decimal {kind} string")
            value = int(value)
        check(type(value) is int and 0 <= value < 1 << (8 * width),
              f"{label}.{name}: expected {kind} integer")
        start = offset - base
        data[start:start + width] = value.to_bytes(width, "little")
    return bytes(data)


def _fixture(compiler, instructions, accounts, *, batch, decimal):
    p = compiler.p
    check(type(instructions) is list and 1 <= len(instructions) <= 8,
          "instructions: expected 1 to 8 input objects")
    forbidden = {"invoke", "create_pda", "move_lamports", "close", "close_pda", "__rbi_close_owned"}
    check(not p.pdas and not p.remaining and not p.group
          and not any(row[0] in forbidden for _, row in p.body)
          and not any(op == 0x85 and src == 0 for op, _, src, *_ in compiler.insns),
          "unsupported effects: expected data only, without syscalls or remaining accounts")
    check(type(accounts) is dict and accounts.keys() == p.accounts.keys(),
          "accounts: expected exactly the declared accounts")
    data = [_pack(f"instructions[{i}]" if batch else "inputs", p.inputs, inputs, p.input_size, decimal=decimal)
            for i, inputs in enumerate(instructions)]
    initial = {}
    for name, role in p.accounts.items():
        check(role.flags <= {"mut", "owned", "signer"} and role.size is not None
              and not (role.target or role.alias or role.interface or role.pinned),
              f"{name}: expected fixed data account")
        initial[name] = _pack(name, role.fields, accounts[name], role.size, 88, decimal=decimal)
    return data, initial


def simulate(compiler, elf, inputs, accounts, *, field_encoding="integer"):
    """Run the matching Compiler.build() image. Only program errors are statuses."""
    return _run(compiler, elf, [inputs], accounts, batch=False, field_encoding=field_encoding)


def simulate_batch(compiler, elf, instructions, accounts, *, field_encoding="integer"):
    """Validate all inputs first, then execute one atomic transaction."""
    return _run(compiler, elf, instructions, accounts, batch=True, field_encoding=field_encoding)


def _run(compiler, elf, instructions, accounts, *, batch, field_encoding):
    check(field_encoding in ("integer", "decimal"), "unknown field encoding")
    decimal = field_encoding == "decimal"
    data, initial = _fixture(compiler, instructions, accounts, batch=batch, decimal=decimal)
    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

    # Public deterministic seeds, never wallet keys. The payer is not an instruction account.
    pid = Pubkey.from_bytes(bytes([92]) * 32)
    payer = Keypair.from_seed(bytes(32))
    signers = [payer]
    metas = []
    fixtures = {}
    balance = 10**9
    for i, (name, role) in enumerate(compiler.p.accounts.items(), 1):
        key = Keypair.from_seed(bytes([i]) * 32)
        signed = "signer" in role.flags
        if signed:
            signers.append(key)
        metas.append(AccountMeta(key.pubkey(), signed, "mut" in role.flags))
        owner = pid if "owned" in role.flags else Pubkey.default()
        fixtures[name] = (key.pubkey(), Account(balance, initial[name], owner))

    vm = LiteSVM()
    calls = [Instruction(pid, payload, metas) for payload in data]
    tx = Transaction.new_signed_with_payer(calls, payer.pubkey(), signers, vm.latest_blockhash())
    signed_bytes = bytes(tx)
    check(len(signed_bytes) <= 1232, "transaction exceeds the packet limit")
    vm.add_program(pid, elf)
    vm.set_account(payer.pubkey(), Account(balance, b"", Pubkey.default()))
    for key, before in fixtures.values():
        vm.set_account(key, before)
    result = vm.send_transaction(tx)
    status = 0
    failed_index = None
    meta = result
    if isinstance(result, FailedTransactionMetadata):
        error = result.err()
        check(isinstance(error, TransactionErrorInstructionError) and 0 <= error.index < len(calls)
              and isinstance(error.err, InstructionErrorCustom) and error.err.code != 0,
              f"unexpected transaction failure: {error}")
        status = error.err.code
        failed_index = error.index
        meta = result.meta()
    fee = meta.fee()
    check(fee == 5000 * len(signers) and vm.get_balance(payer.pubkey()) == balance - fee,
          "unexpected payer fee")

    committed = {}
    for name, (key, before) in fixtures.items():
        after = vm.get_account(key)
        check(after is not None and len(after.data) == len(initial[name])
              and after == Account(balance, after.data, before.owner),
              f"{name}: unexpected account effects")
        role = compiler.p.accounts[name]
        if status or "mut" not in role.flags:
            check(after == before, f"{name}: unexpected committed write")
        committed[name] = {
            field: int.from_bytes(after.data[pos - 88:pos - 88 + SIZES[kind]], "little")
            for field, (pos, kind) in role.fields.items()
        }
        if decimal:
            committed[name] = {field: str(value) for field, value in committed[name].items()}
    receipt = {"status": status, "accounts": committed,
               "compute_units": meta.compute_units_consumed(), "fee": fee}
    if batch:
        receipt.update(failed_index=failed_index, count=len(calls),
                       transaction_sha256=sha256(signed_bytes).hexdigest())
    return receipt
