from run_upgrade import (
    Keypair,
    Account,
    Meta,
    Instruction,
    Transaction,
    LiteSVM,
    SYSTEM,
    u,
    key,
    t22,
    read,
    FailedTransactionMetadata,
    program,
)
from rb import ir
from rb.compiler import Compiler
from rb.language import Program
import hashlib


def compile_src(src):
    return Compiler(Program(ir.encode(src))).build()[0]


hook = key(97)
disc = int.from_bytes(hashlib.sha256(b"spl-transfer-hook-interface:execute").digest()[:8], "little")
guard = compile_src(f"""program limit_hook
checked integers
input discriminator:u64 amount:u64
account source token2022
account mint mint2022
account dest token2022
account authority
require discriminator == {disc}
require source.mint == mint.key
require dest.mint == mint.key
require amount <= 50 else 6001
accept
""")
sender = compile_src(f"""program send
checked integers
input amount:u64
account source mut token_any spl
account mint mint_any spl
account dest mut token_any spl
account authority
callee spl token_interface
callee policy "{hook}"
account members remaining signers 3
invoke(spl,[write(source),read(mint),write(dest),authority(authority),read(policy),signers(members)],[u8(12),u64(amount),u8(6)])
accept
""")
for q, n in [(1, 0), (50, 0), (51, 0), (50, 2), (51, 2), (50, 1)]:
    vm = LiteSVM()
    vm.add_program(program, sender)
    vm.add_program(hook, guard)
    payer = Keypair.from_seed(bytes([45]) * 32)
    members = [Keypair.from_seed(bytes([55 + i]) * 32) for i in range(n)]
    owner = key(90) if n else payer.pubkey()
    if n:
        vm.set_account(
            owner,
            Account(
                10**7,
                bytes([2, 2, 1])
                + b"".join(bytes(k.pubkey()) for k in members)
                + bytes(32 * (11 - n)),
                t22,
            ),
        )
    vm.set_account(payer.pubkey(), Account(10**9, b"", SYSTEM))
    a, b, c = map(key, [11, 12, 13])

    def put(k, data):
        vm.set_account(k, Account(10**7, data, t22))

    put(
        b,
        bytes(36)
        + u(100)
        + bytes([6, 1])
        + bytes(36 + 83)
        + bytes([1, 14, 0, 64, 0])
        + bytes(32)
        + bytes(hook),
    )
    for k, x, o in [(a, 100, owner), (c, 0, key(44))]:
        put(
            k,
            bytes(b)
            + bytes(o)
            + u(x)
            + bytes(36)
            + bytes([1])
            + bytes(56)
            + bytes([2, 15, 0, 1, 0, 0]),
        )
    keys = [a, b, c, owner, t22, hook] + [m.pubkey() for m in members]
    ix = Instruction(
        program, u(q), [Meta(k, k == payer.pubkey() or k in keys[6:], k in [a, c]) for k in keys]
    )
    before = [vm.get_account(k) for k in (a, b, c)]
    r = vm.send_transaction(
        Transaction.new_signed_with_payer(
            [ix], payer.pubkey(), [payer, *members], vm.latest_blockhash()
        )
    )
    failed = isinstance(r, FailedTransactionMetadata)
    meta = r.meta() if failed else r
    print(q, str(r.err()) if failed else "ok", meta.compute_units_consumed())
    if n == 1:
        assert (
            failed
            and "MissingRequiredSignature" in str(r.err())
            and before == [vm.get_account(k) for k in (a, b, c)]
        )
        continue
    assert any(f"Program {hook} invoke" in line for line in meta.logs()), meta.logs()
    assert failed == (q > 50), meta.logs()
    after = [vm.get_account(k) for k in (a, b, c)]
    if failed:
        assert before == after and "6001" in str(r.err())
    else:
        assert [read(after[i].data) for i in (0, 2)] == [100 - q, q] and after[0].data[-1] == after[
            2
        ].data[-1] == 0
