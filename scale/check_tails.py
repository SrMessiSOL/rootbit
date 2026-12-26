from run_upgrade import (
    Keypair,
    Key,
    Account,
    Meta,
    Instruction,
    Transaction,
    LiteSVM,
    SYSTEM,
    u,
    key,
    read,
    FailedTransactionMetadata,
    program,
)
from rb import ir
from rb.compiler import Compiler
from rb.language import Program


def compile_src(src):
    return Compiler(Program(ir.encode(src))).build()[0]


pid = key(83)
for mode, perm in [("readonly", "read_all"), ("writable", "write_all")]:
    src = f"""program forwarding
checked integers
input tag:u8
callee target "{pid}"
account items remaining {mode} 4
invoke(target,[{perm}(items)],[u8(tag)])
accept
"""
    binary = compile_src(src)
    try:
        compile_src(src.replace(perm, "signers"))
    except ValueError:
        pass
    else:
        raise AssertionError("privilege mismatch")
    for n in [1, 2, 4, 5]:
        for grant in (True, False):
            vm = LiteSVM()
            vm.add_program(program, binary)
            body = "program receiver\nchecked integers\ninput tag:u8\n" + "".join(
                f"account a{i} {'mut' if mode == 'writable' else ''} owned amount:u64\n"
                for i in range(n)
            )
            body += (
                "".join(
                    f"a{i}.amount = a{i}.amount + 1\n"
                    if mode == "writable"
                    else f"require a{i}.is_writable == 0\n"
                    for i in range(n)
                )
                + "accept\n"
            )
            vm.add_program(pid, compile_src(body))
            payer = Keypair.from_seed(bytes([43]) * 32)
            vm.set_account(payer.pubkey(), Account(10**9, b"", SYSTEM))
            items = [key(12 + i) for i in range(n)]
            for k in items:
                vm.set_account(k, Account(10**7, u(7), pid))
            ix = Instruction(
                program, b"\0", [Meta(pid, False, False)] + [Meta(k, False, grant) for k in items]
            )
            r = vm.send_transaction(
                Transaction.new_signed_with_payer(
                    [ix], payer.pubkey(), [payer], vm.latest_blockhash()
                )
            )
            failed = isinstance(r, FailedTransactionMetadata)
            assert failed == (n > 4 or (mode == "writable" and not grant)), (mode, n, grant, r)
            assert all(
                vm.get_account(k).data == u(7 + int(mode == "writable" and not failed))
                for k in items
            )
print("16 tail replays")
