from run_settlement import (
    program,
    pool,
    authority,
    bump,
    payer,
    trader,
    source,
    left,
    right,
    dest,
    ma,
    mb,
    lp,
    fee_key,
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
    struct,
    csv,
)
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb.dispatch import bundle

path = Path(__file__).parent


def assemble(file):
    source = (path / file).read_text()
    for name in ("pool_state.inc", "pool_guards.inc"):
        marker = "# include " + name
        if source.count(marker) != 1:
            raise ValueError(marker)
        source = source.replace(marker, (path / name).read_text().rstrip())
    (out / file).write_bytes(source.encode())
    return source


swap = assemble("settle_swap.root")
liq = assemble("liquidity.root")
binary = bundle([(1, swap), (2, liq), (3, liq)])
(out / "pool.so").write_bytes(binary)


def replay_pool(lang, binary):

    vm = LiteSVM().with_transaction_history(0)
    vm.add_program(program, binary)
    vm.set_account(trader, Account(10**9, b"", SYSTEM))
    raw = (
        bytes([1, 1, bump])
        + b"".join(map(bytes, [token, left, right, lp, ma, mb, fee_key]))
        + struct.pack("<8Q", 25, 10000, 0, 0, 0, 0, 0, 0)
        + bytes(33)
    )
    vm.set_account(pool, Account(10**7, raw, program))
    shares = key(40)

    def install(k, m, a, q):
        vm.set_account(
            k,
            Account(10**7, bytes(m) + bytes(a) + u(q) + bytes(36) + bytes([1]) + bytes(56), token),
        )

    install(left, ma, authority, 10000)
    install(right, mb, authority, 20000)
    install(source, ma, trader, 20000)
    install(dest, mb, trader, 10000)
    install(shares, lp, trader, 100)
    vm.set_account(
        lp,
        Account(
            10**7,
            bytes([1, 0, 0, 0]) + bytes(authority) + u(1000) + bytes([6, 1]) + bytes(36),
            token,
        ),
    )
    state = [source, dest, left, right, shares, lp]

    def balances():
        return [read(vm.get_account(k).data) for k in state[:-1]] + [
            int.from_bytes(vm.get_account(lp).data[36:44], "little")
        ]

    with (out / ("pool-" + lang + ".csv")).open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("op qty min_or_max fail calls cu status".split())
        for op, q, bound, fail, calls in [
            (2, 100, 999, True, 0),
            (2, 600, 20000, True, 2),
            (2, 100, 2000, False, 3),
            (1, 101, 1, False, 2),
            (3, 220, 0, True, 1),
            (3, 100, 5000, True, 0),
            (3, 100, 0, False, 3),
            (2, 10, 999, False, 3),
        ]:
            before = [vm.get_account(k) for k in state]
            a, b, x, y, h, s = balances()
            if op == 1:
                accounts = [source, left, right, dest]
                data = bytes([1]) + u(q) + u(bound) + bytes([0])
                paid = (q - 1) * y // (x + q - 1)
                used = (x * paid + y - paid - 1) // (y - paid) + 1
                expected = [a - used, b + paid, x + used, y - paid, h, s]
            else:
                accounts = state
                data = bytes([op]) + u(q) + u(bound) * 2
                sign = 1 if op == 2 else -1
                l, r = [sign * ((q * z + (s - 1 if op == 2 else 0)) // s) for z in (x, y)]
                expected = [a - l, b - r, x + l, y + r, h + sign * q, s + sign * q]
            metas = [
                Meta(k, k == trader, k in accounts)
                for k in [pool, authority, trader, *accounts, token]
            ]
            res = vm.send_transaction(
                Transaction.new_signed_with_payer(
                    [Instruction(program, data, metas)], trader, [payer], vm.latest_blockhash()
                )
            )
            failed = isinstance(res, FailedTransactionMetadata)
            meta = res.meta() if failed else res
            cnt = meta.logs().count(f"Program {token} invoke [2]")
            if failed != fail or cnt != calls:
                raise ValueError((op, q, cnt, meta.logs()[-4:]))
            if fail:
                assert before == [vm.get_account(k) for k in state]
            else:
                assert expected == balances(), (expected, balances())
            assert vm.get_account(pool).data == raw
            w.writerow(
                [
                    op,
                    q,
                    bound,
                    fail,
                    cnt,
                    meta.compute_units_consumed(),
                    str(res.err()) if failed else "ok",
                ]
            )
            print(lang, op, q, fail, cnt, meta.compute_units_consumed())


for lang, code in [
    ("rootbit", binary),
    ("rust", (out / "live-rust.so").read_bytes()),
    ("anchor", (out / "live-anchor.so").read_bytes()),
]:
    print(lang, len(code))
    replay_pool(lang, code)
