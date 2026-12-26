"""Differential Exchange replay. Run from repo root with the output directory."""

import sys, csv
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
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
from rb.dispatch import bundle
from rb.language import SPL22

program = Key.from_string("TkupDoNseygccBCjSsrSpMccjwHfTYwcrjpnDSrFDhC")
t22 = Key.from_string(SPL22)
base = Path(__file__).with_name("exchange.root").read_text()
layout = base.split("account original mut ")[1].splitlines()[0]

errors = {
    "pda.vault": 0,
    "custom.1001": 1,
    "custom.1000": "InsufficientFunds",
    "custom.1002": "IllegalOwner",
    **{
        "owner." + k: "IllegalOwner"
        for k in "source original escrow destination replacement".split()
    },
}


def handler(old, new, n):
    s = base.replace(
        "require original.owner == old.key", "require original.owner == old.key else 1002"
    )
    if old == t22:
        s = (
            s.replace(str(token), str(t22))
            .replace("mut token\n", "mut token2022\n")
            .replace(layout, "mint2022")
            .replace("require original.live == 1\n", "")
        )
    if new == token:
        s = (
            s.replace('new "' + str(t22), 'new "' + str(token))
            .replace("escrow mut token2022", "escrow mut token")
            .replace("destination mut token2022", "destination mut token")
            .replace("replacement mint2022", "replacement " + layout)
            .replace(
                "require op",
                "require replacement.owner == new.key else 1002\nrequire replacement.live == 1\nrequire op",
            )
        )
    if n:
        s = s.replace(
            "account owner signer",
            "account owner" + "".join(f"\naccount member{i} signer" for i in range(n)),
        ).replace("sign(owner)", "read(owner)" + "".join(f",sign(member{i})" for i in range(n)))
    return s.replace("mut token", "mut allow_frozen token")


def run(binary, old, new, case, n, q):
    vm = LiteSVM().with_transaction_history(0)
    vm.add_program(program, binary)
    payer = Keypair.from_seed(bytes([43]) * 32)
    members = [Keypair.from_seed(bytes([100 + i]) * 32) for i in range(n)]
    owner = key(90) if n else payer.pubkey()
    vm.set_account(payer.pubkey(), Account(10**9, b"", SYSTEM))
    if n:
        count = max(n, 2)
        vm.set_account(
            owner,
            Account(
                10**7,
                bytes([2, count, 1])
                + b"".join(bytes(m.pubkey()) for m in members)
                + bytes(32 * (11 - n)),
                old,
            ),
        )
    a, b, c, d, e = map(key, range(11, 16))
    vault, _ = Key.find_program_address([b"token-escrow-authority", bytes(b), bytes(e)], program)

    def put(k, data, p):
        vm.set_account(
            k,
            Account(10**7, data, key(71) if case == "owner" + str([a, b, c, d, e].index(k)) else p),
        )

    def mint(s, dec):
        return bytes([1, 0, 0, 0]) + bytes(key(87)) + u(s) + bytes([dec, 1]) + bytes(36)

    def acct(m, o, x, p, delegate=False, state=1):
        return (
            bytes(m)
            + bytes(o)
            + u(x)
            + (bytes([1, 0, 0, 0]) + bytes(owner) if delegate else bytes(36))
            + bytes([state])
            + bytes(12)
            + u(q - (case == "allowance") if delegate else 0)
            + bytes(36)
            + (bytes([2, 7, 0, 0, 0]) if p == t22 and case == "extended" else b"")
        )

    delegated = case in ("delegate", "allowance")
    put(a, acct(b, key(88) if delegated else owner, q, old, delegated), old)
    put(b, mint(q + 100, 6), old)
    put(c, acct(e, vault, q - 1 if case == "funds" else q + 50, new), new)
    put(d, acct(e, key(89), 9, new, state=2 if case == "frozen" else 1), new)
    put(e, mint(q + 100, 5 if case == "decimals" else 6), new)
    if case in ("fee", "hook", "disabled_hook"):
        assert new == t22
        if case == "fee":
            fee = u(0) + u(99) + bytes([100, 0])
            extra = bytes([1, 0, 108, 0]) + bytes(72) + fee * 2
            ext = bytes([2, 2, 0, 8, 0]) + u(0)
        else:
            extra = (
                bytes([14, 0, 64, 0])
                + bytes(32)
                + (bytes(key(97)) if case == "hook" else bytes(32))
            )
            ext = bytes([2, 15, 0, 1, 0, 0])
        put(e, mint(q + 100, 6) + bytes(83) + bytes([1]) + extra, new)
        put(c, acct(e, vault, q + 50, new) + ext, new)
        put(d, acct(e, key(89), 9, new) + ext, new)
    keys = [a, b, c, d, e, key(91) if case == "vault" else vault, old, new, owner] + [
        m.pubkey() for m in members
    ]
    metas = [Meta(k, i > 8 or (i == 8 and not n), i < 4) for i, k in enumerate(keys)]

    def snapshot():
        return [vm.get_account(k) for k in keys if k != payer.pubkey()]

    before = snapshot()
    tx = Transaction.new_signed_with_payer(
        [Instruction(program, b"\0", metas)],
        payer.pubkey(),
        [payer, *members],
        vm.latest_blockhash(),
    )
    r = vm.send_transaction(tx)
    failed = isinstance(r, FailedTransactionMetadata)
    meta = r.meta() if failed else r
    after = snapshot()
    if failed:
        assert before == after
    else:
        withheld = min(99, (q + 99) // 100) if case == "fee" else 0
        assert [read(after[i].data) for i in [0, 2, 3]] == [0, 50, q + 9 - withheld]
        if case == "fee":
            assert after[3].data[-8:] == u(withheld)
        assert int.from_bytes(after[1].data[36:44], "little") == 100
    inner = [[i.to_json() for i in g] for g in meta.inner_instructions()]
    if "--debug" in sys.argv:
        print(meta.logs())
    return str(r.err()) if failed else "ok", after, inner, meta.compute_units_consumed()


if __name__ == "__main__":
    original = (out / "upgrade-original.so").read_bytes()
    with (out / "upgrade.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            "old new case members amount bytes status candidate state cpi rust_cu rb_cu".split()
        )
        for old, new in [(token, t22), (t22, token), (token, token), (t22, t22)]:
            binary = bundle([(0, handler(old, new, n)) for n in range(12)], errors=errors)
            name = f"upgrade-{int(old == t22)}{int(new == t22)}.so"
            (out / name).write_bytes(binary)
            print(name, len(binary), flush=True)
            for case, n in [
                (c, 0)
                for c in "normal delegate allowance extended funds decimals vault frozen owner0 owner1 owner2 owner3 owner4".split()
            ] + [("multi", i) for i in range(1, 12)]:
                for q in (1, 23456, 2**40):
                    args = old, new, case, n, q
                    a, b = [run(x, *args) for x in (original, binary)]
                    assert (a[0] == "ok") == (
                        case in ("normal", "delegate", "extended") or n >= 2
                    ), (case, a[0])
                    w.writerow(
                        [
                            old == t22,
                            new == t22,
                            case,
                            n,
                            q,
                            len(binary),
                            a[0],
                            b[0],
                            a[1] == b[1],
                            a[2] == b[2],
                            a[3],
                            b[3],
                        ]
                    )
                    assert a[:3] == b[:3], (case, n, a[0], b[0], a[1] == b[1], a[2] == b[2])
