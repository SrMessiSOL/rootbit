import sys
from run_upgrade import (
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
    bundle,
    Path,
)
from run_upstream import ata

pid = key(93)
src = Path(__file__).with_name("asks.root").read_text()


def run_ask(binary, q, p, case, native=False, creators=1, maker_fee=False):
    vm = LiteSVM().with_transaction_history(0)
    vm.add_program(pid, binary)
    payer = Keypair.from_seed(bytes([42]) * 32)
    t = payer.pubkey()
    vm.set_account(t, Account(10**9, b"", SYSTEM))
    m, l, r = key(13), key(15), key(16)

    if native:
        r = Key.from_string("So11111111111111111111111111111111111111112")
        vm.set_account(m, Account(10**7, b"", SYSTEM))

    def associated(owner, mint):
        return Key.find_program_address([bytes(owner), bytes(token), bytes(mint)], ata)[0]

    v, bump = Key.find_program_address(
        [b"stateless_offer", bytes(m), bytes(l), bytes(r), u(q), u(p)], pid
    )
    if case == "alternate":
        for alt in range(bump - 1, -1, -1):
            try:
                v = Key.create_program_address(
                    [b"stateless_offer", bytes(m), bytes(l), bytes(r), u(q), u(p), bytes([alt])],
                    pid,
                )
            except Exception as exc:
                if type(exc).__name__ != "PubkeyError":
                    raise
                continue
            bump = alt
            break
        else:
            raise AssertionError("no alternative")
    keys = [
        m,
        t,
        associated(m, l),
        associated(m, r),
        associated(t, r),
        associated(t, l),
        l,
        r,
        v,
        token,
    ]

    def put(i, mint, owner, x):
        delegate = i == 2
        data = (
            bytes(mint)
            + bytes(owner)
            + u(x)
            + (bytes([1, 0, 0, 0]) + bytes(v) if delegate else bytes(36))
            + bytes([1])
            + bytes(12)
            + u((q - (case == "allowance")) if delegate else 0)
            + bytes(36)
        )
        vm.set_account(keys[i], Account(10**7, data, token))

    put(2, l, m, q - (case == "sell"))
    if native:
        keys[3:5] = [m, t]
        keys.append(SYSTEM)
    else:
        put(3, r, m, 5)
        put(4, r, t, p - (case == "pay"))
    put(5, l, t, 7)

    fee = 0
    if case == "royalty":
        mpl = Key.from_string("metaqbxxUerdq28cj1RbAWkYQm3ybzjb6a8bt518x1s")
        mint, fee_mint = (r, l) if maker_fee else (l, r)
        asset = Key.find_program_address([b"metadata", bytes(mpl), bytes(mint)], mpl)[0]
        creator = key(80)
        keys.append(asset)
        for i in range(creators):
            keys.append(key(80 + i))
            if not native:
                keys.append(associated(key(80 + i), fee_mint))

        def string(b):
            return len(b).to_bytes(4, "little") + b

        shares = [100 // creators + (i < 100 % creators) for i in range(creators)]
        data = (
            bytes([4])
            + bytes(m)
            + bytes(mint)
            + string(b"Test")
            + string(b"X")
            + string(b"uri" * q)
            + bytes([244, 1])
            + (
                bytes([1, creators, 0, 0, 0])
                + b"".join(bytes(key(80 + i)) + bytes([1, shares[i]]) for i in range(creators))
                if creators
                else bytes([0])
            )
        )
        vm.set_account(asset, Account(10**7, data, mpl))
        for i in range(creators):
            if native:
                vm.set_account(key(80 + i), Account(10**7, b"", SYSTEM))
            else:
                put(12 + 2 * i, fee_mint, key(80 + i), 0)
        payments = [(q if maker_fee else p) * 500 // 10000 * s // 100 for s in shares]
        fee = sum(payments)

    def snap():
        return [vm.get_account(k) for k in keys if k != t]

    before = snap()
    ix = Instruction(
        pid,
        bytes([0, int(case == "royalty")]) + u(q) + u(p) + bytes([bump]),
        [
            Meta(
                k, k == t, 2 <= i <= 5 or (native and i < 2) or (i >= 12 and (native or i % 2 == 0))
            )
            for i, k in enumerate(keys)
        ],
    )
    res = vm.send_transaction(
        Transaction.new_signed_with_payer([ix], t, [payer], vm.latest_blockhash())
    )
    failed = isinstance(res, FailedTransactionMetadata)
    meta = res.meta() if failed else res
    if native:
        assert vm.get_account(t).lamports == 10**9 - meta.fee() - (0 if failed else p)
    if failed:
        assert before == snap()
    elif native:
        if case == "royalty":
            for i, payment in enumerate(payments):
                assert vm.get_account(key(80 + i)).lamports == 10**7 + payment
        assert vm.get_account(m).lamports == 10**7 + p - fee
        assert [read(vm.get_account(keys[i]).data) for i in [2, 5]] == [0, 7 + q]
    else:
        assert [read(vm.get_account(k).data) for k in keys[2:6]] == [
            0,
            5 + p - (0 if maker_fee else fee),
            0,
            7 + q - (fee if maker_fee else 0),
        ]
        if case == "royalty":
            for i in range(creators):
                assert read(vm.get_account(keys[12 + 2 * i]).data) == payments[i]
    if "--debug" in sys.argv:
        print(meta.logs())
    return (
        str(res.err()) if failed else "ok",
        snap(),
        [[i.to_json() for i in g] for g in meta.inner_instructions()],
        meta.compute_units_consumed(),
    )


if __name__ == "__main__":
    original = (out / "asks-original.so").read_bytes()
    binary = bundle(
        [
            ((0, 0), src),
            ((0, 0), Path(__file__).with_name("asks_native.root").read_text()),
            ((0, 1), Path(__file__).with_name("asks_royalty_sol.root").read_text()),
            ((0, 1), Path(__file__).with_name("asks_royalty.root").read_text()),
        ],
        errors={"custom.1003": "InvalidAccountData"},
    )
    print(len(original), len(binary))
    for case in ["ok", "allowance", "sell", "pay", "alternate"]:
        for q, p in [(1, 2), (23, 10), (2**40, 2**35)]:
            a, b = [run_ask(x, q, p, case) for x in [original, binary]]
            if q == 1:
                print(case, a[0], b[0], a[3], b[3])
            assert (a[0] == "ok") == (case in ("ok", "alternate")) and a[:3] == b[:3], (
                a[1] == b[1],
                a[2] == b[2],
            )

    for case in ["ok", "allowance", "sell", "alternate", "pay"]:
        for q, p in [(1, 2), (23, 10), (2**40, 2**22)]:
            if case == "pay":
                p = 10**9
            a, b = [run_ask(x, q, p, case, True) for x in [original, binary]]
            if q == 1:
                print("SOL", case, a[0], b[0], a[3], b[3])
            assert (a[0] == "ok") == (case in ("ok", "alternate")) and a[:3] == b[:3], (
                a[1] == b[1],
                a[2] == b[2],
            )

    for q, p in [(1, 1), (1, 100), (4, 1234), (23, 10000)]:
        a, b = [run_ask(x, q, p, "royalty") for x in [original, binary]]
        print("royalty", a[0], b[0], a[3], b[3])
        assert a[0] == "ok" and a[:3] == b[:3]

    gaps = []
    for native, count in [(False, 0), (False, 2), (True, 1)]:
        a, b = [run_ask(x, 7, 1234, "royalty", native, count) for x in [original, binary]]
        assert a[0] == "ok"
        print("coverage", native, count, a[0], b[0], a[:3] == b[:3])
        if a[:3] != b[:3]:
            gaps.append((native, count))
    if gaps:
        raise SystemExit(f"Unmatched metadata cases: {gaps}")

    for native, maker_fee in [(False, False), (False, True), (True, False)]:
        for n in range(6):
            a, b = [
                run_ask(x, 123, 4567, "royalty", native, n, maker_fee) for x in [original, binary]
            ]
            print(native, maker_fee, n, a[0], b[0])
            assert a[0] == "ok" and a[:3] == b[:3]

    for q in (1, 123):
        for n in range(6):
            a, b = [run_ask(x, q, 4567, "royalty", True, n, True) for x in (original, binary)]
            assert (a[0] == "ok") == (n == 0 or q == 1) and a[:3] == b[:3], (
                q,
                n,
                a[0],
                b[0],
                a[2] == b[2],
            )
    print("native maker royalty matrix passed")
