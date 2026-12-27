from run_upgrade import (
    LiteSVM,
    Keypair,
    key,
    Account,
    SYSTEM,
    Meta,
    Instruction,
    Transaction,
    u,
    FailedTransactionMetadata,
)
from rb.compiler import Compiler
from rb.language import Program
from rb import ir

src = """program disburse
checked integers
input amount:u64
account payer signer mut
callee system "11111111111111111111111111111111"
account batches remaining group 4 record readonly recipient writable
for i in 0..len(batches)
invoke(system,[write_sign(payer),write(recipient)],[u8(2),u8(0),u8(0),u8(0),u64(amount)])
done
accept
"""
binary = Compiler(Program(ir.encode(src))).build()[0]
for count, case in [
    (0, "ok"),
    (1, "ok"),
    (3, "ok"),
    (4, "ok"),
    (5, "limit"),
    (2, "short"),
    (2, "duplicate"),
    (2, "readonly"),
]:
    vm = LiteSVM()
    program = key(99)
    vm.add_program(program, binary)
    payer = Keypair.from_seed(bytes([43]) * 32)
    vm.set_account(payer.pubkey(), Account(10**9, b"", SYSTEM))
    metas = [Meta(payer.pubkey(), True, True), Meta(SYSTEM, False, False)]
    for i in range(count):
        wr = key(20 + i)
        vm.set_account(wr, Account(10**7, b"", SYSTEM))
        metas.extend(
            [Meta(key(60 + i), False, False), Meta(wr, False, i == 0 or case != "readonly")]
        )
    if case == "short":
        metas.pop()
    if case == "duplicate":
        metas[-1] = metas[-3]
    r = vm.send_transaction(
        Transaction.new_signed_with_payer(
            [Instruction(program, u(7), metas)], payer.pubkey(), [payer], vm.latest_blockhash()
        )
    )
    assert isinstance(r, FailedTransactionMetadata) == (case != "ok"), (count, case, r)
    for i in range(count):
        assert vm.get_account(key(20 + i)).lamports == 10**7 + (7 if case == "ok" else 0)
print("8 group cases passed")
