"""One VM and one immutable program across the whole sequence."""

from run_upstream import (
    Key,
    Keypair,
    Account,
    Meta,
    Instruction,
    Transaction,
    LiteSVM,
    SYSTEM,
    out,
    u,
    key,
    ata,
    token,
    read,
    FailedTransactionMetadata,
)
from solders.sysvar import CLOCK, RENT
import struct


def rw(k):
    return Meta(k, False, True)


def ro(k):
    return Meta(k, False, False)


if not __debug__:
    raise ValueError("assertions required")
for name, address in [
    ("timelock", "21ocGLz9gwTrRDFHpYrBJQiEnCGsGtCHcUUPVnjPvLn8"),
    ("rate-limit", "8uuAoanxj1GtA2fS1fpkA4qA79w7se4cmuMvGH2zkWKr"),
]:
    program = Key.from_string(address)
    vm = LiteSVM().with_transaction_history(0)
    vm.add_program(program, (out / (name + "-rootbit-original.so")).read_bytes())
    payer, signer = [Keypair.from_seed(bytes([i]) * 32) for i in [43, 17]]
    admin = signer.pubkey()
    dst = key(3)
    for k in (payer.pubkey(), admin, dst):
        vm.set_account(k, Account(10**9, b"", SYSTEM))
    vault = Key.find_program_address([b"vault", bytes(admin), u(1)], program)[0]
    auth = Meta(admin, True, True)

    def send(data, accounts, fail=False):
        sigs = [payer] + ([signer] if auth in accounts else [])
        tx = Transaction.new_signed_with_payer(
            [Instruction(program, data, accounts)], payer.pubkey(), sigs, vm.latest_blockhash()
        )
        res = vm.send_transaction(tx)
        if isinstance(res, FailedTransactionMetadata) != fail:
            raise ValueError((name, data, res))

    clock = vm.get_clock()
    clock.unix_timestamp = 11
    vm.set_clock(clock)
    base = [auth, rw(vault)]
    if name == "timelock":
        send(bytes(1) + u(1) + u(30), base + [ro(SYSTEM), ro(RENT)])

        def propose(i):
            prop = Key.find_program_address([b"proposal", bytes(vault), u(i)], program)[0]
            send(bytes([4]) + u(17), base + [rw(prop), ro(dst), ro(SYSTEM), ro(CLOCK), ro(RENT)])
            return prop

        p = propose(0)
        metas = [rw(vault), rw(p), rw(admin), rw(dst), ro(CLOCK), ro(RENT)]
        saved = [vm.get_account(k) for k in [vault, p, admin]]
        send(bytes([2]) + u(0), metas, True)
        assert saved == [vm.get_account(k) for k in [vault, p, admin]]
        clock.unix_timestamp = 41
        vm.set_clock(clock)
        send(bytes([2]) + u(0), metas)
        assert vm.get_account(p) is None
        p = propose(1)
        send(bytes([3]) + u(1), [auth, ro(vault), rw(p)])
        assert vm.get_account(p) is None and vm.get_account(vault).data[-16:] == u(17) + u(2)
        for data in (b"", b"\xff", b"\0"):
            send(data, base + [ro(SYSTEM), ro(RENT)], True)
    else:
        mint = key(7)
        vm.set_account(mint, Account(10**7, bytes(44) + bytes([6, 1]) + bytes(36), token))
        src = Key.find_program_address([bytes(vault), bytes(token), bytes(mint)], ata)[0]
        send(
            bytes(1) + struct.pack("<QBQQBQQ", 1, 0, 88, 13, 1, 3, 10),
            base + [ro(mint), rw(src), ro(token), ro(ata), ro(SYSTEM), ro(CLOCK), ro(RENT)],
        )
        # Seed external liquidity once. Preserve generated ATA metadata.
        original = vm.get_account(src)
        vm.set_account(
            src, Account(original.lamports, original.data[:64] + u(90) + original.data[72:], token)
        )
        vm.set_account(
            dst,
            Account(
                10**7,
                bytes(mint) + bytes(admin) + u(10) + bytes(36) + bytes([1]) + bytes(56),
                token,
            ),
        )
        for qty, fail in [(3, False), (86, True), (2, False)]:
            before = [vm.get_account(k) for k in (vault, src, dst)]
            send(bytes([1]) + u(qty), base + [rw(src), rw(dst), ro(token), ro(CLOCK)], fail)
            if fail:
                assert before == [vm.get_account(k) for k in (vault, src, dst)]
        assert [read(vm.get_account(k).data) for k in (src, dst)] == [85, 15]
    print(name, "passed")
