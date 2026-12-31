"""Bounded classic SPL Transfer fixture for a single trusted inline program."""
from hashlib import sha256

from .agent_vm import _pack
from .language import SPL, address, check


def simulate(program, image, amounts):
    roles = list(program.accounts.values())
    check(not program.pdas and not program.remaining and not program.group
          and list(program.inputs.values()) == [(0, "u64")] and program.input_size == 8
          and len(roles) == 4 and roles[0].target == address(SPL)
          and [role.flags for role in roles] == [set(), {"mut", "token"}, {"mut", "token"}, {"signer"}]
          and roles[3].size is None and not any(role.alias or role.pinned for role in roles),
          "expected one u64, classic SPL Token, two writable token accounts and a signer")
    check(type(amounts) is list and 1 <= len(amounts) <= 8,
          "expected 1 to 8 unsigned decimal amounts")
    field, = program.inputs
    data = [_pack(f"amounts[{i}]", program.inputs, {field: amount}, 8, decimal=True)
            for i, amount in enumerate(amounts)]

    from solders.account import Account
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.token.state import TokenAccount, TokenAccountState
    from solders.transaction import Transaction
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import InstructionErrorCustom, TransactionErrorInstructionError

    # Public test seeds shared with the interoperability reference. No RPC.
    payer, actor = (Keypair.from_seed(bytes([i]) * 32) for i in (37, 38))
    owner = actor.pubkey()
    mint, src, dst, recipient = (Pubkey.from_bytes(bytes([i]) * 32) for i in range(80, 84))
    pid = Pubkey.from_string("Fg6PaFpoGXkYsidMpWTK6W2BeZ7FEfcYkg476zPFsLnS")
    token = Pubkey.from_string(SPL)

    def wallet(authority, quantity):
        state = TokenAccount(mint, authority, quantity, None, TokenAccountState.Initialized, None, 0)
        return Account(10**8, bytes(state), token)

    vm = LiteSVM()
    vm.add_program(pid, image)
    system = Account(10**9, b"", Pubkey.default())
    vm.set_account(payer.pubkey(), system)
    vm.set_account(owner, system)
    vm.set_account(src, wallet(owner, 7))
    vm.set_account(dst, wallet(recipient, 5))
    keys = [AccountMeta(token, False, False), AccountMeta(src, False, True),
            AccountMeta(dst, False, True), AccountMeta(owner, True, False)]
    calls = [Instruction(pid, payload, keys) for payload in data]
    tx = Transaction.new_signed_with_payer(calls, payer.pubkey(), [payer, actor], vm.latest_blockhash())
    check(len(bytes(tx)) <= 1232, "transaction exceeds the packet limit")
    result = vm.send_transaction(tx)
    status, failed, meta = 0, None, result
    if isinstance(result, FailedTransactionMetadata):
        error = result.err()
        check(isinstance(error, TransactionErrorInstructionError)
              and 0 <= error.index < len(calls) and isinstance(error.err, InstructionErrorCustom)
              and error.err.code != 0, f"unexpected transaction failure: {error}")
        status, failed, meta = error.err.code, error.index, result.meta()
    fee = meta.fee()
    check(fee == 10000 and vm.get_account(owner) == system
          and vm.get_account(payer.pubkey()) == Account(10**9 - fee, b"", Pubkey.default()),
          "unexpected authority or payer change")

    transfers = []
    addresses = tx.message.account_keys
    for index, group in enumerate(meta.inner_instructions()):
        for item in group:
            ix = item.instruction()
            raw = bytes(ix.data)
            check(item.stack_height() == 2 and addresses[ix.program_id_index] == token
                  and [addresses[k] for k in ix.accounts] == [src, dst, owner]
                  and len(raw) == 9 and raw[0] == 3, "expected classic SPL transfer CPI")
            transfers.append(dict(index=index, amount=str(int.from_bytes(raw[1:], "little"))))
    # A failed CPI is an observation, not a committed transfer.
    moved = 0 if status else sum(int(step["amount"]) for step in transfers)
    check(0 <= moved <= 7 and vm.get_account(src) == wallet(owner, 7 - moved)
          and vm.get_account(dst) == wallet(recipient, 5 + moved), "unexpected committed SPL state")
    return dict(status=status, failed_index=failed, count=len(data), fee=fee,
                compute_units=meta.compute_units_consumed(), cpis=len(transfers), transfers=transfers,
                balances=[str(7 - moved), str(5 + moved)],
                message_sha256=sha256(bytes(tx.message)).hexdigest(),
                transaction_sha256=sha256(bytes(tx)).hexdigest())
