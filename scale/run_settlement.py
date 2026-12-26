"""SPL Token Swap v1 packed state. Both directions with zero owner fees."""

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
    token,
    read,
    FailedTransactionMetadata,
)
import struct, csv

if not __debug__:
    raise ValueError("assertions required")
program = key(38)
pool = key(7)
authority, bump = Key.find_program_address([bytes(pool)], program)
payer = Keypair.from_seed(bytes([20]) * 32)
trader = payer.pubkey()
source, left, right, dest, ma, mb, lp, fee_key = map(key, range(8, 16))


def run(binary, lang, reverse, w):
    vm = LiteSVM().with_transaction_history(0)
    vm.add_program(program, binary)
    vm.set_account(trader, Account(10**9, b"", SYSTEM))
    raw = (
        bytes([1, 1, bump])
        + b"".join(map(bytes, [token, left, right, lp, ma, mb, fee_key]))
        + struct.pack("<8Q", 25, 10000, 0, 0, 0, 0, 0, 0)
        + bytes(33)
    )
    assert len(raw) == 324
    vm.set_account(pool, Account(10**7, raw, program))

    def install(account, mint, owner, qty, state=1):
        vm.set_account(
            account,
            Account(
                10**7,
                bytes(mint) + bytes(owner) + u(qty) + bytes(36) + bytes([state]) + bytes(56),
                token,
            ),
        )

    install(source, mb if reverse else ma, trader, 20000)
    install(left, ma, authority, 100000)
    install(right, mb, authority, 200000)
    install(dest, ma if reverse else mb, trader, 0)
    accounts = [source, right, left, dest] if reverse else [source, left, right, dest]
    metas = [
        Meta(k, k == trader, k in accounts) for k in [pool, authority, trader, *accounts, token]
    ]

    for label, q, m in [
        ("swap", 1000, 1),
        ("slippage", 1000, 9000),
        ("funds", 30000, 1),
        ("frozen", 1000, 1),
        ("overflow", 1000, 1),
        ("resume", 100, 0),
        ("small", 12, 0),
        ("trade", 1001, 1),
        ("dust", 1, 0),
        ("zero", 0, 0),
    ]:
        if label == "frozen":
            saved = vm.get_account(dest)
            install(dest, ma if reverse else mb, trader, read(saved.data), 2)
        if label == "overflow":
            install(dest, ma if reverse else mb, trader, 2**64 - 1)
        if label == "resume":
            vm.set_account(dest, saved)
        before = [vm.get_account(k) for k in accounts]
        s, x, y, d = [read(a.data) for a in before]
        fee = max(1, q * 25 // 10000) if q else 0
        paid = (q - fee) * y // (x + q - fee)
        used = (x * paid + y - paid - 1) // (y - paid) + fee
        ix = Instruction(program, bytes([1]) + u(q) + u(m) + bytes([reverse]), metas)
        tx = Transaction.new_signed_with_payer([ix], trader, [payer], vm.latest_blockhash())
        res = vm.send_transaction(tx)
        failure = isinstance(res, FailedTransactionMetadata)
        meta = res.meta() if failure else res
        if failure != (label in ("slippage", "funds", "frozen", "overflow", "dust", "zero")):
            raise ValueError((label, meta.logs()))
        after = [vm.get_account(k) for k in accounts]
        if failure:
            assert before == after
            paid = used = 0
        else:
            assert [read(a.data) for a in after] == [s - used, x + used, y - paid, d + paid]
        assert vm.get_account(pool).data == raw
        calls = sum(line == f"Program {token} invoke [2]" for line in meta.logs())
        print(label, meta.compute_units_consumed(), calls, flush=True)
        assert calls == {
            "slippage": 0,
            "funds": 1,
            "frozen": 0,
            "overflow": 0,
            "dust": 0,
            "zero": 0,
        }.get(label, 2)
        w.writerow(
            [
                lang,
                len(binary),
                reverse,
                label,
                q,
                m,
                used,
                paid,
                calls,
                meta.compute_units_consumed(),
                str(res.err()) if failure else "ok",
            ]
        )


if __name__ == "__main__":
    with (out / "matched.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("lang bytes reverse case input minimum spent paid calls cu status".split())
        for lang, filename in [
            ("rootbit", "pool"),
            ("rust", "live-rust"),
            ("anchor", "live-anchor"),
        ]:
            for reverse in (0, 1):
                print(lang, reverse)
                run((out / (filename + ".so")).read_bytes(), lang, reverse, w)
