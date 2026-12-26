"""Replay original and experimental handlers with the SPL account order."""

from run_settlement import *
from pathlib import Path
import sys

if not __debug__:
    raise RuntimeError("assertions required")
shares = key(40)
host = key(41)


def fixture(code):
    vm = LiteSVM().with_transaction_history(0)
    vm.add_program(program, code)
    vm.set_account(trader, Account(10**10, b"", SYSTEM))
    vm.set_account(pool, Account(10**7, bytes(324), program))
    for k, m, a, q in [
        (source, ma, trader, 2000000),
        (dest, mb, trader, 4000000),
        (left, ma, authority, 100000),
        (right, mb, authority, 200000),
        (shares, lp, trader, 0),
        (fee_key, lp, key(44), 0),
        (host, lp, key(45), 0),
    ]:
        vm.set_account(
            k,
            Account(10**7, bytes(m) + bytes(a) + u(q) + bytes(36) + bytes([1]) + bytes(56), token),
        )
    for k, s in [(lp, 0), (ma, 2100000), (mb, 4200000)]:
        vm.set_account(
            k,
            Account(
                10**7,
                bytes([1, 0, 0, 0]) + bytes(authority) + u(s) + bytes([6, 1]) + bytes(36),
                token,
            ),
        )
    return vm


def step(vm, data, keys):
    ix = Instruction(
        program,
        data,
        [
            Meta(
                k,
                k == trader,
                k in [left, right, source, dest, shares, lp, fee_key, host]
                or k == pool
                and data[0] == 0,
            )
            for k in keys
        ],
    )
    accounts = [pool, source, dest, left, right, shares, lp, fee_key, host, ma, mb]
    before = [vm.get_account(k) for k in accounts]
    rec = vm.send_transaction(
        Transaction.new_signed_with_payer([ix], trader, [payer], vm.latest_blockhash())
    )
    bad = isinstance(rec, FailedTransactionMetadata)
    meta = rec.meta() if bad else rec
    after = [vm.get_account(k) for k in accounts]
    if bad:
        assert before == after
    return (
        str(rec.err()) if bad else "ok",
        meta.compute_units_consumed(),
        after,
        [[ix.to_json() for ix in group] for group in meta.inner_instructions()],
    )


def scenarios(curve, param, fees):
    yield (
        "init",
        b"\0" + struct.pack("<8Q", *fees) + bytes([curve]) + u(param) + bytes(24),
        [pool, authority, left, right, lp, fee_key, shares, token],
    )
    base = [pool, authority, trader]
    for label, q, m, reverse in [
        ("swap", 1000, 1, False),
        ("reverse", 1000, 1, True),
        ("slip", 1000, 9999999, False),
        ("zero", 0, 0, False),
        ("dust", 1, 0, False),
    ]:
        ab = (
            [dest, right, left, source, lp, fee_key, mb, ma]
            if reverse
            else [source, left, right, dest, lp, fee_key, ma, mb]
        )
        yield label, b"\1" + u(q) + u(m), base + ab + [token] * 3 + ([host] if fees[2] else [])
    yield (
        "deposit",
        b"\2" + u(10000000) + u(999999) * 2,
        base + [source, dest, left, right, lp, shares, ma, mb] + [token] * 3,
    )
    yield (
        "withdraw",
        b"\3" + u(10000000) + u(1) * 2,
        base + [lp, shares, left, right, source, dest, fee_key, ma, mb] + [token] * 3,
    )
    yield (
        "single-in",
        b"\4" + u(1000) + u(1),
        base + [source, left, right, lp, shares, ma, token, token],
    )
    yield (
        "single-out",
        b"\5" + u(100) + u(999999999),
        base + [lp, shares, left, right, dest, fee_key, mb, token, token],
    )


if __name__ == "__main__":
    for curve, param in [(0, 0), (1, 2), (2, 10000)]:
        for fees in [(25, 10000, 0, 0, 0, 0, 0, 0), (25, 10000, 5, 10000, 1, 100, 1, 5)]:
            vm = fixture((out / "upstream.so").read_bytes())
            for name, data, keys in scenarios(curve, param, fees):
                status, cu, after, logs = step(vm, data, keys)
                print(curve, fees[2], name, status, cu, read(after[5].data))
                if name == "init" and status != "ok":
                    print(logs[-5:])
                    break
