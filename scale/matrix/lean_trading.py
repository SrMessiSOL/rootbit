"""Unscored signed direct-trade diagnostics for the existing Lean comparison."""
from dataclasses import replace
from hashlib import sha256
from struct import pack, pack_into, unpack_from

from scale.matrix import lean
from scale.matrix.lean_scan import initial_digest


QUANTITIES = (26, 27, 125, 126, 262, 263, 999, 1000)
WIRE_LIMIT = 1232
SLOT = 500_000_000


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def contents(account, data):
    from solders.account import Account
    return Account(account.lamports, bytes(data), account.owner, account.executable, account.rent_epoch)


def collateral(initial, portfolios, free, short=0):
    state = dict(initial)
    for side, key in enumerate(portfolios, 1):
        src = initial[key]
        data = bytearray(src.data)
        require(len(data) == 904 and not any(data[112:]), "expected empty portfolios")
        data[72:104] = bytes([side]) * 32
        pack_into("<Q", data, 104, free - (short == side))
        state[key] = contents(src, data)
    return state


def margins(q):
    return tuple((q * bps + 9999) // 10000 for bps in (80, 380))


def rounds(pair):
    dex, bid, ask, buyer, seller, first, second = pair.keys

    def order(x, y, reducing=False):
        keys = (dex, ask, bid, seller, buyer, first, second) if reducing else pair.keys
        return replace(pair, keys=keys,
                       data=pack("<BBBQQBBQQ", 11, reducing, reducing, x, 0, reducing, reducing, y, 0))

    for q in QUANTITIES:
        cash = margins(q)[1] + margins(q+1)[1]
        close = order(1, 1, True)
        series = [order(1, 1), order(q-1, q), order(q-1, q, True), close, close]
        for length, short, failure in ((2, 0, None), (2, 1, 1), (2, 2, 1),
                                       (3, 0, None), (4, 0, None), (5, 0, 4)):
            yield q, cash, short, series[:length], failure


def paired(args, replay, image, reference):
    rows = measure_lifecycle(args, replay, image, reference)
    require(all(r["rootbit_cu"] <= r["original_cu"] for r in rows), "paired lifecycle cost drift")
    return rows


def measure_lifecycle(args, replay, image, reference):
    _, (pair,), _, initial, pid, wallets, payer, bid, (control, _) = args
    rows = []
    for q, cash, short, calls, failure in rounds(pair):
        state = collateral(initial, pair.keys[1:3], cash, short)
        label = f"paired lifecycle {q} {len(calls)} {short}"
        inputs = (label, calls, failure, state, pid, wallets, payer, bid)
        (base, cost), first = replay(*inputs, [control, reference])
        (test, repeated), second = replay(*inputs, [image, reference])
        require(first == second and cost == repeated, (label, "input or reference drift"))
        rows.append(dict(quantity=q, cash=cash, short_side=short, instructions=len(calls),
                         failure=failure, original_cu=base, rootbit_cu=test, lean_cu=cost, **first))
    return rows


def opening(initial, portfolios, markets, active, prior, *, units_each=125, market_ids=None):
    """Independent final bytes for the fixed mark, no fees, two opposing owners."""
    require(2 <= active <= min(len(markets), 8), "unsupported number of positions")
    state = dict(initial)
    legs = [bytearray(768), bytearray(768)]
    upkeep = required = 0
    for i, key in enumerate(markets[:active]):
        acc = initial[key]
        data = bytearray(acc.data)
        units = units_each + (1000 if prior and i < 2 else 0)
        maintenance, margin = margins(units)
        upkeep += maintenance
        required += margin
        pack_into("<5Q", data, 320, units, units, units, units, 2)
        state[key] = contents(acc, data)
        for side, row in enumerate(legs, 1):
            number = i+1 if market_ids is None else market_ids[i]
            pack_into("<BB6xQ32s6Q", row, i*96, 1, side, number, bytes(key), units, 1 << 62,
                      0, maintenance, margin, maintenance)
    for key, records in zip(portfolios, legs, strict=True):
        data = bytearray(initial[key].data)
        cash, = unpack_from("<Q", data, 104)
        require(cash >= required, "unfunded opening")
        pack_into("<4Q", data, 104, cash-upkeep, upkeep, upkeep, required)
        data[136:] = records
        state[key] = contents(initial[key], data)
    return state


def outcome(image, pid, payer, initial, tx, expected, failure, *, error='InvalidArgument'):
    from solders.litesvm import LiteSVM
    from solders.transaction_metadata import FailedTransactionMetadata
    from solders.transaction_status import InstructionErrorFieldless, TransactionErrorInstructionError

    vm = LiteSVM()
    vm.warp_to_slot(SLOT)
    vm.add_program(pid, image)
    vm.airdrop(payer, 10**9)
    for key, record in initial.items():
        vm.set_account(key, record)
    result = vm.send_transaction(tx)
    failed = isinstance(result, FailedTransactionMetadata)
    err = result.err() if failed else None
    wanted = None if failure is None else TransactionErrorInstructionError(
        failure, getattr(InstructionErrorFieldless, error))
    require(err == wanted, ("unexpected order outcome", err, wanted))
    meta = result.meta() if failed else result
    require(not any(meta.inner_instructions()) and not meta.return_data().data
            and not any(s.startswith("Program log:") for s in meta.logs()), "unexpected order effects")
    for key, account in (initial if failed else expected).items():
        require(vm.get_account(key) == account, ("unexpected account state", key))
    require(vm.get_balance(payer) == 10**9 - meta.fee(), "wrong payer fee")
    return meta.fee(), meta.compute_units_consumed()


def boundary(args, image, reference, *, extended=False):
    from solders.instruction import AccountMeta, Instruction
    from solders.litesvm import LiteSVM
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction

    _, (pair,), _, initial, pid, wallets, payer, bid, _ = args
    _, _, ask, buyer, seller, first, second = pair.keys
    state = collateral(initial, (bid, ask), 10_000)
    books = [first, second]
    seed = LiteSVM()
    seed.warp_to_slot(SLOT)
    blockhash = seed.latest_blockhash()
    signers = [wallets[k] for k in (payer, buyer, seller)]
    rows, large = [], []
    for n in range(2, 17):
        if n > 2:
            key = Pubkey.from_bytes(sha256(f"rootbit/lean-core/trade/{n}".encode()).digest())
            data = bytearray(initial[first].data)
            pack_into("<Q", data, 8, n)
            state[key] = contents(initial[first], data)
            books.append(key)
        for work in ((2, n) if 3 <= n <= 9 else (2,)):
            body = b"".join(pack("<BBQQ", 0, 0, 125 if i < work else 0, 0) for i in range(n))
            call = replace(pair, keys=(*pair.keys[:5], *books), writable=(bid, ask, *books),
                           data=b"\x0b"+body)
            for prior in (False, True):
                calls = [pair, call] if prior else [call]
                ixs = [Instruction(pid, c.data, [AccountMeta(k, k in c.signed, k in c.writable)
                                                for k in c.keys]) for c in calls]
                tx = Transaction.new_signed_with_payer(ixs, payer, signers, blockhash)
                wire = bytes(tx)
                row = dict(markets=n, requested=work, prior=prior, wire_bytes=len(wire),
                           tx_sha256=sha256(wire).hexdigest(),
                           initial_sha256=initial_digest(SLOT, calls, state, pid, payer, bid))
                if len(wire) > WIRE_LIMIT:
                    if not any(r["prior"] == prior for r in large):
                        large.append(row)
                    continue
                expected = opening(state, (bid, ask), books, work, prior) if work <= 8 else None
                lean_error = int(prior) if work > 8 else None
                root_error = lean_error if extended else (int(prior) if n > 2 else None)
                fee, cu = outcome(image, pid, payer, state, tx, expected, root_error)
                other, lean_cu = outcome(reference, pid, payer, state, tx, expected, lean_error)
                require(fee == other and min(cu, lean_cu) > 0, "fee or compute mismatch")
                rows.append(dict(row, rootbit_invalid_argument_at=root_error,
                                 lean_invalid_argument_at=lean_error, fee=fee, rootbit_cu=cu, lean_cu=lean_cu))
    require({(r["prior"], r["markets"]) for r in large} == {(False, 16), (True, 15)},
            "changed transaction boundary")
    return rows, large


def measure(observed, replay, image, reference):
    require(__debug__ and sha256(reference).hexdigest() == lean.LEAN_SHA, "expected verified Lean reference")
    args, = (args for args, _, _, _ in observed if args[0] == "paired open")
    _, (pair,), failure, initial, _, _, _, bid, (control, original) = args
    require(sha256(control).hexdigest() == lean.ROOTBIT_SHA and original == reference and failure is None
            and pair.keys[1] == bid and pair.data == b"\x0b"+pack("<BBQQ", 0, 0, 1000, 0)*2
            and all(unpack_from("<Q", initial[k].data, 288)[0] == SLOT for k in pair.keys[5:]),
            "changed paired fixture")
    lifecycle = paired(args, replay, image, reference)
    arity, oversized = boundary(args, image, reference)
    keys = [(r["initial_sha256"], r["tx_sha256"]) for r in lifecycle + arity]
    require(len(lifecycle) == 48 and len(arity) == 41 and len(keys) == len(set(keys)),
            "missing or repeated trade history")
    return dict(lifecycle=lifecycle, arity=arity, oversized=oversized)


def markdown(result):
    pairs = result["lifecycle"]
    rows = result["arity"]
    commits = sum(r["failure"] is None for r in pairs)
    gaps = sum(r["rootbit_invalid_argument_at"] != r["lean_invalid_argument_at"] for r in rows)
    lines = ["### Direct trade beyond the scored histories", "",
             f"Two markets, {commits} matching commits and {len(pairs)-commits} matching late rollbacks "
             "at the margin and rounding boundaries. Both owners retain their stored matcher keys.",
             f"Of {len(rows)} separate market-count probes, {gaps} diverge. Rootbit requires at most "
             "two markets even when only two positions open. Lean accepts eight active positions. "
             "Both reject nine, for potentially different reasons. These probes do not change the pinned score.",
             "", "| Initial two-market trade | Last fitting market count | Bytes | First over | Bytes |",
             "|---|---:|---:|---:|---:|"]
    for over in sorted(result["oversized"], key=lambda r: r["prior"]):
        last = max((r for r in rows if r["prior"] == over["prior"] and r["requested"] == 2),
                   key=lambda r: r["markets"])
        lines.append(f'| {"Yes" if over["prior"] else "No"} | {last["markets"]} | {last["wire_bytes"]} | '
                     f'{over["markets"]} | {over["wire_bytes"]} |')
    return lines
