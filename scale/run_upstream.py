"""Replay actual upstream Anchor and Pinocchio handlers on local LiteSVM.
Their effects are independently checked here, outside the normalized benchmark.
"""

import csv, hashlib, json, struct, sys
from pathlib import Path
from solders.pubkey import Pubkey as Key
from solders.litesvm import LiteSVM
from solders.account import Account
from solders.instruction import Instruction, AccountMeta as Meta
from solders.transaction import Transaction
from solders.keypair import Keypair
from solders.transaction_metadata import FailedTransactionMetadata
from solders.system_program import ID as SYSTEM

out = Path(sys.argv[1])
if not __debug__:
    raise RuntimeError("run without -O to retain assertions")
token = Key.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
ata = Key.from_string("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")


def u(n):
    return struct.pack("<Q", n)


def h(k):
    return hashlib.sha256(k.encode()).digest()[:8]


def read(b):
    return int.from_bytes(b[64:72], "little")


def key(i):
    return Key.from_bytes(bytes([i]) * 32)


def run(name, lang, case, seed):
    a = lang == "anchor"
    rb = lang == "rootbit"
    from solders.sysvar import CLOCK, RENT

    path = out / f"{name}-{lang}-original.so"
    if rb and "--bundle" not in sys.argv:
        path = out / (
            "withdraw.so" if name == "rate-limit" else ("cancel.so" if case == 5 else "execute.so")
        )
    program = Key.from_string(
        "8uuAoanxj1GtA2fS1fpkA4qA79w7se4cmuMvGH2zkWKr"
        if name == "rate-limit"
        else "21ocGLz9gwTrRDFHpYrBJQiEnCGsGtCHcUUPVnjPvLn8"
    )
    if rb and case >= 10 and "--bundle" not in sys.argv:
        path = out / (
            "init_rate.so"
            if name == "rate-limit"
            else ("init_timelock.so" if case <= 11 else "propose.so")
        )
    vm = LiteSVM().with_transaction_history(0)
    vm.add_program(program, path.read_bytes())
    payer = Keypair.from_seed(bytes([43]) * 32)
    signer = Keypair.from_seed(bytes([seed]) * 32)
    admin = signer.pubkey()
    vm.set_account(payer.pubkey(), Account(10**9, b"", SYSTEM))
    vm.set_account(admin, Account(10**9, b"", SYSTEM))
    clock = vm.get_clock()
    clock.unix_timestamp = 11
    vm.set_clock(clock)
    dst = key(3)
    if case >= 10:
        vault, bump = Key.find_program_address([b"vault", bytes(admin), u(1)], program)
        header = h("account:Vault") if a else bytes([1, 1])
        keys = [Meta(admin, True, True), Meta(vault, False, True)]

        def ro(k):
            return Meta(k, False, False)

        def tag(s, n):
            return h("global:" + s) if a else bytes([n])

        code = None
        extra = None
        if name == "rate-limit":
            mint = key(7)
            vm.set_account(mint, Account(10**7, bytes(44) + bytes([6, 1]) + bytes(36), token))
            extra = Key.find_program_address([bytes(vault), bytes(token), bytes(mint)], ata)[0]
            keys.extend([ro(mint), Meta(extra, False, True), ro(token), ro(ata), ro(SYSTEM)])
            if rb:
                keys.extend([ro(CLOCK), ro(RENT)])
            if case == 11:
                code = 1
            ix = tag("initialize", 0) + struct.pack(
                "<QBQQBQQ", 1, 0, 88 if case == 10 else 0, 13, 1, 3, 10
            )
            expect = (
                header
                + bytes([bump])
                + u(1)
                + bytes(admin)
                + bytes(mint)
                + struct.pack("<qBQQQQBQQQQ", 11, 0, 88, 13, 88, 0, 1, 3, 10, 3, 0)
            )
        else:
            expect = header + bytes(admin) + u(30) + u(0)
            if case <= 11:
                ix = tag("initialize", 0) + u(1) + u(30 if case == 10 else 0)
                keys.append(ro(SYSTEM))
                if rb:
                    keys.append(ro(RENT))
                if case == 11:
                    code = 0
            else:
                vm.set_account(vault, Account(10**8, expect, program))
                expect = expect[:-8] + u(1)
                extra = Key.find_program_address([b"proposal", bytes(vault), u(0)], program)[0]
                keys.append(Meta(extra, False, True))
                if case == 12 or rb:
                    keys.append(ro(dst))
                keys.append(ro(SYSTEM))
                if rb:
                    keys.extend([ro(CLOCK), ro(RENT)])
                ix = (
                    tag("propose_withdraw", 1) if case == 12 else tag("propose_set_delay", 4)
                ) + u(17)
                body = (
                    (h("account:Proposal") if a else bytes([2, 1]))
                    + bytes(vault)
                    + u(41)
                    + bytes([case - 12])
                    + u(17)
                    + (bytes(dst) if case == 12 else bytes(32))
                )
        rec = vm.send_transaction(
            Transaction.new_signed_with_payer(
                [Instruction(program, ix, keys)],
                payer.pubkey(),
                [payer, signer],
                vm.latest_blockhash(),
            )
        )
        failed = isinstance(rec, FailedTransactionMetadata)
        status = json.loads(rec.err().to_json()) if failed else None
        meta = rec.meta() if failed else rec
        if status != (None if code is None else [0, code + (6000 if a or rb else 0)]):
            raise ValueError((name, lang, case, status, meta.logs()[-6:]))
        v = vm.get_account(vault)
        cost = 0
        if failed:
            assert v is None and (extra is None or vm.get_account(extra) is None)
        else:
            assert v.owner == program and v.data == expect, (v.data.hex(), expect.hex())
            if case == 10:
                cost += v.lamports
            else:
                assert v.lamports == 10**8
            if extra is not None:
                x = vm.get_account(extra)
                cost += x.lamports
                if case == 10:
                    assert x.owner == token and x.data[:72] == bytes(mint) + bytes(vault) + u(0)
                else:
                    assert x.owner == program and x.data == body, (x.data.hex(), body.hex())
        assert vm.get_account(admin).lamports == 10**9 - cost
        assert vm.get_account(payer.pubkey()).lamports == 10**9 - meta.fee()
        return [name, lang, case, seed, path.stat().st_size, status, meta.compute_units_consumed()]

    if name == "rate-limit":
        vault, bump = Key.find_program_address([b"vault", bytes(admin), u(1)], program)
        mint = key(7)
        src = Key.find_program_address([bytes(vault), bytes(token), bytes(mint)], ata)[0]
        hdr = (
            (h("account:Vault") if a else bytes([1, 1]))
            + bytes([bump])
            + u(1)
            + bytes(admin)
            + bytes(mint)
        )

        def data(t, bal, carry, cnt, frac):
            return hdr + struct.pack("<qBQQQQBQQQQ", t, 0, 88, 13, bal, carry, 1, 3, 10, cnt, frac)

        initial = data(10, 4, 0, 1, 0)
        vm.set_account(vault, Account(10**8, initial, program))
        for account, authority, qty in [(src, vault, 1 if case == 3 else 90), (dst, admin, 10)]:
            raw = bytes(mint) + bytes(authority) + u(qty) + bytes(36) + bytes([1]) + bytes(56)
            vm.set_account(account, Account(10**7, raw, token))
        amount = [3, 11, 0, 3][case]
        ix = (h("global:withdraw") if a else bytes([1])) + u(amount)
        accounts = [
            Meta(admin, True, True),
            Meta(vault, False, True),
            Meta(src, False, True),
            Meta(dst, False, True),
            Meta(token, False, False),
        ]
        if rb:
            accounts.append(Meta(CLOCK, False, False))
        code = [None, 0, 2, 1][case]
    else:
        vault = key(seed + 50)
        prop = Key.find_program_address([b"proposal", bytes(vault), u(0)], program)[0]
        initial = (h("account:Vault") if a else bytes([1, 1])) + bytes(admin) + u(30) + u(1)
        floor = vm.minimum_balance_for_rent_exemption(len(initial))
        vm.set_account(vault, Account(floor + 100, initial, program))
        vm.set_account(dst, Account(10**7, b"", SYSTEM))
        eta = 12 if case == 1 else 11
        setdelay = case == 4
        amount = 101 if case == 3 else 17
        body = (
            (h("account:Proposal") if a else bytes([2, 1]))
            + bytes(vault)
            + u(eta)
            + bytes([int(setdelay)])
            + u(amount)
            + (bytes(32) if setdelay else bytes(key(8) if case == 2 else dst))
        )
        vm.set_account(prop, Account(10**7, body, program))
        ix = h("global:execute") if a else bytes([2])
        accounts = [Meta(vault, False, True), Meta(prop, False, True), Meta(admin, False, True)]
        if not setdelay:
            accounts.append(Meta(dst, False, True))
        elif a:
            accounts.append(Meta(program, False, False))
        if rb:
            ix += u(0)
            if setdelay:
                accounts.append(Meta(dst, False, True))
            accounts.extend([Meta(CLOCK, False, False), Meta(RENT, False, False)])
        if case == 5:
            ix = h("global:cancel") if a else bytes([3]) + (u(0) if rb else b"")
            accounts = [Meta(admin, True, True), Meta(vault, False, False), Meta(prop, False, True)]
        code = [None, 1, 2, 3, None, None][case]
    signers = [payer, signer] if name == "rate-limit" or case == 5 else [payer]
    tx = Transaction.new_signed_with_payer(
        [Instruction(program, ix, accounts)], payer.pubkey(), signers, vm.latest_blockhash()
    )
    rec = vm.send_transaction(tx)
    failed = isinstance(rec, FailedTransactionMetadata)
    status = json.loads(rec.err().to_json()) if failed else None
    meta = rec.meta() if failed else rec
    if status != (
        None
        if code is None
        else [0, code + (6000 if (a or rb) and not (name == "rate-limit" and case == 3) else 0)]
    ):
        raise ValueError((name, lang, case, status, meta.logs()[-5:]))
    v = vm.get_account(vault)
    if name == "rate-limit":
        assert v.data == (initial if failed else data(11, 7, 10, 0, 3))
        assert (read(vm.get_account(src).data), read(vm.get_account(dst).data)) == (
            (1 if case == 3 else 90, 10) if failed else (87, 13)
        )
        assert v.lamports == 10**8
        assert vm.get_account(admin).lamports == 10**9
    else:
        expect = initial[:-16] + u(17) + u(1) if setdelay else initial
        assert v.data == expect
        delta = 0 if failed or setdelay or case == 5 else amount
        assert v.lamports == floor + 100 - delta and vm.get_account(dst).lamports == 10**7 + delta
        assert vm.get_account(admin).lamports == 10**9 + (0 if failed else 10**7)
        if failed:
            assert vm.get_account(prop).data == body
        else:
            assert vm.get_account(prop) is None or vm.get_account(prop).lamports == 0
    assert vm.get_account(payer.pubkey()).lamports == 10**9 - meta.fee()
    return [name, lang, case, seed, path.stat().st_size, status, meta.compute_units_consumed()]


if __name__ == "__main__":
    with (out / ("dispatch.csv" if "--bundle" in sys.argv else "originals.csv")).open(
        "w", newline=""
    ) as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("name lang case seed bytes status cu".split())
        for name, count in [("rate-limit", 4), ("timelock", 6)]:
            for lang in ["anchor", "pinocchio", "rootbit"]:
                for case in [*range(count), *range(10, 12 if count == 4 else 14)]:
                    for seed in range(17, 25):
                        row = run(name, lang, case, seed)
                        w.writerow(row)
                    print(name, lang, case, flush=True)
