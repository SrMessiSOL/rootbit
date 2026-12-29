"""Experimental owned groups. Keep frozen scores and known control gaps intact."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from struct import pack, pack_into

from scale.matrix import lean_trading as tr
from scale.matrix.lean_trading import require


def extend(routes, flags):
    source = Path(__file__).with_suffix(".root").read_text(encoding="utf8")
    return [*routes, (11, source)], dict(flags, group_fallback=True, group_wire_bounds=True,
                                         errors={**flags["errors"], "duplicate.legs": "InvalidArgument"},
                                         trailing_inputs=set(flags["trailing_inputs"]) | {source},
                                         group_input_strides={source: 18})


def orders(args, limits):
    """Original excluded trade plus signed role, wire, sparse and lifecycle probes."""
    from solders.pubkey import Pubkey

    _, (pair,), _, initial, pid, wallets, payer, bid, _ = args
    dex, _, ask, buyer, seller, first, second = pair.keys
    original, state = limits
    books = list(original.keys[5:])
    for i in (2, 3):
        market = Pubkey.from_bytes(sha256(f"extra-market-{i}".encode()).digest())
        data = bytearray(state[books[0]].data)
        pack_into("<Q", data, 8, i)
        state = {**state, market: tr.contents(state[books[0]], data)}
        books.append(market)
    third = replace(original, keys=original.keys+tuple(books[1:]),
                    writable=original.writable+tuple(books[1:]), data=b"\x0b"+original.data[1:]*3)
    require(third.data == b"\x0b"+pack("<BBQQ", 0, 0, 1000, 0)*3, "changed original exclusion")
    yield "third market", [third], state, tr.opening(state, third.keys[1:3], books, 3, False, units_each=1000), None

    books = [first, second]
    state = tr.collateral(initial, (bid, ask), 10_000)
    for n in range(3, 9):
        market = Pubkey.from_bytes(sha256(f"group-history-{n}".encode()).digest())
        books.append(market)
        data = bytearray(initial[first].data)
        pack_into("<Q", data, 8, n)
        state = {**state, market: tr.contents(initial[first], data)}
        if n not in (3, 5, 8):
            continue

        def order(q, reduce=False, skip=None):
            prefix = (dex, ask, bid, seller, buyer) if reduce else pair.keys[:5]
            body = b"".join(pack("<BBQQ", reduce, reduce, 0 if i == skip else q, 0) for i in range(n))
            return replace(pair, keys=(*prefix, *books), writable=(bid, ask, *books), data=b"\x0b"+body)

        start, add = order(125), order(250)
        trim, close = order(250, True), order(125, True)
        opened = tr.opening(state, (bid, ask), books, n, False)
        raised = tr.opening(state, (bid, ask), books, n, False, units_each=375)
        sparse = tr.opening(state, (bid, ask), [first, *books[2:]], n-1, False,
                            market_ids=[1, *range(3, n+1)])
        yield f"sparse {n}", [order(125, skip=1)], state, sparse, None
        yield f"add {n}", [start, add], state, raised, None
        yield f"reduce {n}", [start, add, trim], state, opened, None
        if n == 8:
            # Retain a signed, explicitly unexecuted size control.
            yield "four orders 8", [start, add, trim, close], state, None, "oversized"
            yield "close from opened 8", [close], opened, state, None
        else:
            yield f"close {n}", [start, add, trim, close], state, state, None
        yield f"late reduction {n}", [start, trim], state, None, "InvalidArgument"
        if n == 3:
            duplicate = replace(start, keys=(*start.keys[:-1], second))
            yield "duplicate", [duplicate], state, None, "InvalidArgument"
            same = replace(start, keys=(dex, bid, bid, *start.keys[3:]))
            yield "same portfolio", [same], state, None, "InvalidArgument"
            same = replace(start, keys=(dex, bid, ask, buyer, buyer, *books), signed=(buyer,))
            yield "same authority", [same], state, None, "InvalidArgument"
            wrong = bytearray(opened[bid].data)
            pack_into("<Q", wrong, 136+96*2+72, 9)
            invalid = {**opened, bid: tr.contents(opened[bid], wrong)}
            price = bytearray(order(1, skip=2).data)
            pack_into("<Q", price, 11, 10**12+1)
            yield "mixed invalid", [replace(start, data=bytes(price))], invalid, None, "InvalidAccountData"
            short = replace(start, data=start.data[:-1])
            yield "truncated", [short], state, None, "InvalidInstructionData"
            yield "truncated after open", [start, short], state, None, "InvalidInstructionData"
            yield "out of order", [replace(start, keys=(*start.keys[:-2], market, second))], state, None, "InvalidArgument"
            yield "unsigned", [replace(start, signed=(buyer,))], state, None, "MissingRequiredSignature"
            yield "read only", [replace(start, writable=start.writable[:-1])], state, None, "InvalidAccountData"


def histories(args, limits, image, reference):
    result, excluded = replay_orders(args, orders(args, limits), image, reference)
    require(len(excluded) == 1, "missing size control")
    return result, excluded[0]


def replay_orders(args, cases, image, reference):
    from solders.instruction import AccountMeta, Instruction
    from solders.litesvm import LiteSVM
    from solders.transaction import Transaction

    *_, pid, wallets, payer, bid, _ = args
    vm = LiteSVM()
    vm.warp_to_slot(tr.SLOT)
    result = []
    excluded = []
    for name, calls, state, expected, error in cases:
        ixs = [Instruction(pid, c.data, [AccountMeta(k, k in c.signed, k in c.writable)
                                        for k in c.keys]) for c in calls]
        keys = dict.fromkeys([payer, *(k for call in calls for k in call.signed)])
        tx = Transaction.new_signed_with_payer(ixs, payer, [wallets[k] for k in keys], vm.latest_blockhash())
        if error == "oversized":
            require(len(bytes(tx)) > tr.WIRE_LIMIT, (name, "unexpected wire size"))
            excluded.append(dict(case=name, wire_bytes=len(bytes(tx)), tx_sha256=sha256(bytes(tx)).hexdigest()))
            continue
        require(len(bytes(tx)) <= tr.WIRE_LIMIT, (name, "oversized", len(bytes(tx))))
        failure = len(calls)-1 if error else None
        costs = []
        for which, elf in (("lean", reference), ("rootbit", image)):
            try:
                fee, cu = tr.outcome(elf, pid, payer, state, tx, expected, failure, error=error)
            except ValueError as exc:
                raise ValueError((name, which, str(exc))) from exc
            costs.append((fee, cu))
        (other, lean_cu), (fee, rootbit_cu) = costs
        require(fee == other and min(lean_cu, rootbit_cu) > 0, (name, "fee or CU"))
        result.append(dict(case=name, error=error, failure=failure, wire_bytes=len(bytes(tx)), fee=fee,
                           lean_cu=lean_cu, rootbit_cu=rootbit_cu, tx_sha256=sha256(bytes(tx)).hexdigest(),
                           initial_sha256=tr.initial_digest(tr.SLOT, calls, state, pid, payer, bid)))
    return result, excluded


def measure(check, routes, opts, original, rows, observed, replay, reference, inventory, compare, linked):
    from scale.matrix.lean_profiles import delta

    grouped, flags = extend(routes, opts)
    image = check.bundle(grouped, **flags)
    report = check.check_bundle(grouped, image, reads=True, **flags)
    handlers = report["handlers"]
    added, = [h for h in handlers if h["selectors"] == [11] and h["group_passes"]]
    retained = dict(handlers=[h for h in handlers if h is not added])
    require(inventory(retained) == inventory(linked), "changed linked memory inventory")
    require(sha256(image).hexdigest() == report["elf_sha256"], "unbound group image")
    sites = {k: len(added[k]) for k in ("sites", "scalar_reads", "group_passes")}
    sites["wire_bounds"] = len(added["wire_bounds"])
    require(sites["wire_bounds"] == 5 and sites["sites"] == 24 and sites["group_passes"] == 2 and sites["scalar_reads"] > 0,
            "wrong group memory coverage")

    copies = [r.copy() for r in rows]
    agreement = compare(copies, observed, replay, [image, reference])
    costs = [r["owner_cu"] for r in copies]
    change = delta(original["original_cu"], costs)
    paired, = [a for a, *_ in observed if a[0] == "paired open"]
    opening, = [a for a, *_ in observed if a[0] == "trade open"]
    (one,) = opening[1]
    arity, oversized = tr.boundary(paired, image, reference, extended=True)
    lifecycle = tr.paired(paired, replay, image, reference)
    additional, excluded = histories(paired, (one, opening[3]), image, reference)
    control = original["trading"]
    require(oversized == control["oversized"], "different packet boundary")
    for name, new in (("arity", arity), ("lifecycle", lifecycle)):
        for left, right in zip(control[name], new, strict=True):
            require(all(left[k] == right[k] for k in ("initial_sha256", "tx_sha256", "lean_cu")),
                    (name, "signed input drift"))
    keys = [(r["initial_sha256"], r["tx_sha256"]) for r in arity + lifecycle + additional]
    require(len(additional) == 25 and len(set(keys)) == len(keys), "missing or repeated group probe")
    from scale.matrix import lean_variants
    result = dict(sha256=report["elf_sha256"], size=len(image), prior_size=original["size"],
                memory=sites, change=change, original_cu=costs, exact=agreement["exact"],
                readonly=agreement["readonly"], arity=arity, oversized=oversized,
                lifecycle=lifecycle, additional=additional, excluded=excluded)
    result["shared"] = lean_variants.measure(check, grouped, flags, report, rows, observed, replay,
                                             reference, inventory, compare, result)
    return result


def markdown(data):
    c = data["change"]
    lines = ["### Experimental variable-account selector 11", "",
             f'ELF {data["size"]} bytes ({data["size"]-data["prior_size"]:+d}), SHA-256 {data["sha256"]}.',
             f'On the same {c["cases"]} histories, {data["exact"]} match exactly, '
             f'{data["readonly"]} still differ on read-only errors. '
             f'{c["lower"]} get cheaper and {c["higher"]} cost more ({c["delta"]:+d} CU).',
             f'All {len(data["arity"])} market-count probes, {len(data["lifecycle"])} paired histories '
             f'and {len(data["additional"])} other probes match, including the prior third-market exclusion. '
             'They remain outside the historical score. The older single-market exclusions remain visible.',
             'These controls use paired positions, unchanged indices, no fees and a fixed mark. '
             'The legacy packet with four orders across eight markets exceeds the limit at '
             f'{data["excluded"]["wire_bytes"]:,} bytes. '
             'The separate eight-market close starts from an open state.', "",
             "| Markets | Requested | Prior trade | Wire bytes | Fails at | Rootbit CU | Lean CU |",
             "|---:|---:|---|---:|---:|---:|---:|"]
    for r in data["arity"]:
        lines.append(f'| {r["markets"]} | {r["requested"]} | {r["prior"]} | {r["wire_bytes"]} | '
                     f'{r["lean_invalid_argument_at"]} | {r["rootbit_cu"]} | {r["lean_cu"]} |')
    from scale.matrix import lean_variants
    return [*lines, "", *lean_variants.markdown(data)]
