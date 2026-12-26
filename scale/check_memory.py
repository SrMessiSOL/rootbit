"""Local checks of v4 byte access and rollback on unrelated account layouts."""

from check_transfers import (
    Account,
    Meta,
    Keypair,
    LiteSVM,
    Instruction,
    Transaction,
    FailedTransactionMetadata,
    key,
    root,
    base,
    sys,
)

sys.path.insert(0, str(root))
from rb import ir
from rb.compiler import compile_program


def word(n):
    return n.to_bytes(8, "little")


def run(path, cases, prior=bytes(16)):
    blob, model = ir.encode_typed((base / path).read_text())
    assert model.analysis.entry
    binary = compile_program(blob)[0]
    for i, (data, args, expected) in enumerate(cases):
        vm = LiteSVM()
        payer = Keypair()
        pid = key(50)
        vm.add_program(pid, binary)
        vm.airdrop(payer.pubkey(), 10**10)
        metas = []
        for j, d in enumerate([*data, prior]):
            k = key(60 + j)
            vm.set_account(k, Account(10**9, d, pid))
            metas.append(Meta(k, False, j == len(data)))
        ix = Instruction(pid, args, metas)
        tx = Transaction.new_signed_with_payer([ix], payer.pubkey(), [payer], vm.latest_blockhash())
        res = vm.send_transaction(tx)
        assert isinstance(res, FailedTransactionMetadata) == (expected is None), (path, i, res)
        for m, d in zip(metas, [*data, expected if expected is not None else prior]):
            assert vm.get_account(m.pubkey) == Account(10**9, d, pid), (path, i)
    print(path, len(cases), len(binary))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    cases = []
    for n in (0, 7, 8, 9, 31, 65):
        d = bytes(range(n))
        for off in (0, 1, 3, max(0, n - 8), n, 2**64 - 1):
            cases.append(([d], word(off), word(n) + d[off : off + 8] if off + 8 <= n else None))
    run("record_read.root", cases)

    def header(kind):
        return word(5784119745589622272) + word(16 + kind * 65536)

    p = header(2) + bytes(9411 - 16) + word(456)
    m = header(1) + bytes(1190 - 16)
    cases = [([m + bytes(1797 * n), p], b"", word(n) + word(456)) for n in (1, 2, 5)]
    cases.extend(
        ([a, b], b"", None)
        for a, b in [
            (m[:-1], p),
            (m + b"x", p),
            (m, p[:-1]),
            (m, p + b"x"),
            (m, bytes(len(p))),
            (header(2) + m[16:], p),
            (m, header(1) + p[16:]),
        ]
    )
    run("../tests/data/v4/layout.root", cases)

    header = word(1) + word(3)
    for old in (bytes(8), b"\x01ABCDEFG" + word(2), bytes(24), bytes(24) + b"tail"):
        expected = b"\x02" + old[1:8] + word(3) + word(7) + old[24:]
        run(
            "journal_upgrade.root",
            [
                ([header], word(7), expected),
                ([header + b"extra"], word(7), expected),
                ([header[:-1]], word(7), None),
                ([bytes(16)], word(7), None),
            ],
            old,
        )

    payload = bytes(range(18))
    run(
        "region_io.root",
        [
            ([payload], word(off), payload[off : off + 16] if off <= 2 else None)
            for off in (0, 1, 2, 3, 2**64 - 1)
        ],
    )

    data = bytes(16)
    run(
        "journal_scan.root",
        [([data], word(1), word(1)), ([data], word(2), None), ([data], word(2**64 - 1), None)]
        + [([bytes(i) + b"x" + bytes(15 - i)], word(1), word(int(i == 0))) for i in range(16)],
        bytes(8),
    )

    run(
        "region_write.root",
        [
            ([bytes(1)], word(n), bytes(n) + word(42) + bytes(1 - n) if n <= 1 else None)
            for n in (0, 1, 2, 2**64 - 1)
        ],
        bytes(9),
    )
