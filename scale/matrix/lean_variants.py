"""Compare exact dispatch and shared dispatch with identical signed inputs."""
from dataclasses import replace
from hashlib import sha256
from struct import pack, pack_into, unpack_from

from scale.matrix import lean_group, lean_trading as tr
from scale.matrix.lean_trading import require


def books_for(label, initial, keys, n):
    from solders.pubkey import Pubkey
    state = dict(initial)
    books = list(keys)
    for i in range(len(keys)+1, n+1):
        key = Pubkey.from_bytes(sha256(f"{label}/{i}".encode()).digest())
        data = bytearray(initial[keys[0]].data)
        pack_into("<Q", data, 8, i)
        state[key] = tr.contents(initial[keys[0]], data)
        books.append(key)
    return state, books


def changed(state, key, at, value):
    data = bytearray(state[key].data)
    pack_into("<Q", data, at, value)
    return {**state, key: tr.contents(state[key], data)}


def competing(args):
    """Nine nonzero orders consume nine distinct slots even at short exposure."""
    _, (pair,), _, initial, *_ = args
    bid, ask = pair.keys[1:3]
    state, books = books_for("capacity", initial, pair.keys[5:], 9)
    data = b"\x0b"+pack("<BBQQ", 0, 0, 125, 0)*9
    call = replace(pair, keys=(*pair.keys[:5], *books), writable=(bid, ask, *books), data=data)
    price = data[:11]+pack("<Q", 10**12+1)+data[19:]
    for label, bad, start, error in (
            ("over price", replace(call, data=price), state, "InvalidArgument"),
            ("over cap", call, changed(state, books[0], 248, 1), "InvalidArgument"),
            ("over stale", call, changed(state, books[0], 288, 0), "InvalidArgument"),
            ("over mark", call, changed(state, books[0], 280, 0), "InvalidArgument"),
            ("bad last header", call, changed(state, books[-1], 0, 0), "InvalidAccountData"),
            ("truncated", replace(call, data=data[:-1]), state, "InvalidInstructionData"),
            ("unsigned", replace(call, signed=call.signed[:1]), state, "MissingRequiredSignature"),
            ("last read only", replace(call, writable=call.writable[:-1]), state, "InvalidAccountData")):
        yield "capacity "+label, [bad], start, None, error
    yield "capacity after opening", [pair, replace(call, data=price)], state, None, "InvalidArgument"


def wind_down(args, *, single=False):
    """Two independent physical layouts. Positive accrued gains stay unpaid."""
    _, (call,), _, initial, *_ = args
    bid, ask = call.keys[1:3]
    for n in ((1,) if single else (3, 5, 8)):
        state, books = books_for("wind", initial, call.keys[5:], n)
        order = replace(call, keys=(*call.keys[:5], *books), writable=(bid, ask, *books),
                        data=call.data[:1]+call.data[1:]*n)
        for delta in (0, 9_999_999, 10_000_000, 10_000_000_000):
            start, expected = state.copy(), state.copy()
            for i, key in enumerate(books):
                # Buyer is short and seller is long. Opposite movements
                # are deliberately excluded from this gain-only trial.
                changes = (delta, delta//2 if i else 0)
                before = bytearray(state[key].data)
                pack_into("<QQ", before, 304, (1 << 62)+changes[1], (1 << 62)+changes[0])
                start[key] = tr.contents(state[key], before)
                gains = [1000*d//10**10 for d in changes]
                pack_into("<5Q", before, 320, 0, 0, 0, 0, 0)
                pack_into("<Q", before, 376, sum(gains))
                expected[key] = tr.contents(state[key], before)
            for side, owner in enumerate((bid, ask)):
                account = initial[owner]
                data = bytearray(account.data[:136])+bytearray(768)
                cash, = unpack_from("<Q", data, 104)
                pack_into("<3Q", data, 112, 8*n, 8*n, 38*n)
                after = data.copy()
                pack_into("<4Q", after, 104, cash+8*n, 0, 0, 0)
                for i, key in enumerate(books):
                    slot = i if single else ((3*i + (7 if side else 0)) % 8)
                    offset = 136 + slot*96
                    data[offset:offset+96] = account.data[136:232]
                    pack_into("<Q32s", data, offset+8, i+1, bytes(key))
                    adjustment = delta if not side else delta//2 if i else 0
                    amount = 1000*adjustment//10**10
                    if amount:
                        pack_into("<QQ32s3Q", after, offset, 1, i+1, bytes(key), 0, 0, amount)
                start[owner] = tr.contents(account, data)
                expected[owner] = tr.contents(account, after)
            yield f"wind down {n} {delta}", [order], start, expected, None
            if not single and delta == 10**10:
                invalid = replace(order, data=order.data[:-8]+pack("<Q", 10**12+1))
                yield f"late wind down {n}", [invalid], start, None, "InvalidInstructionData"


def asymmetric(args):
    """Same opposing quantity but independent slots in the two portfolios."""
    _, (pair,), _, initial, *_ = args
    bid, ask = pair.keys[1:3]
    for n in (3, 5, 8):
        state, books = books_for("scatter", initial, pair.keys[5:], n)
        prefix = pair.keys[:5]
        def layout(q):
            rows = tr.opening(state, (bid, ask), books, n, False, units_each=q)
            for k, bias in ((bid, 1), (ask, 5)):
                data = rows[k].data
                out = bytearray(data[:136])+bytearray(768)
                for i in range(n):
                    off = 136+((bias+3*i) % 8)*96
                    out[off:off+96] = data[136+i*96:232+i*96]
                rows[k] = tr.contents(rows[k], out)
            return rows
        opened = layout(125)
        for name, q, reduce, target in (("add", 250, False, layout(375)), ("reduce", 50, True, layout(75)),
                                        ("close", 125, True, state), ("look", 0, False, opened)):
            keys = (prefix[0], ask, bid, *reversed(prefix[3:])) if reduce else prefix
            call = replace(pair, keys=(*keys, *books), writable=(bid, ask, *books),
                           data=b"\x0b"+pack("<BBQQ", reduce, reduce, q, 0)*n)
            yield f"asymmetric {name} {n}", [call], opened, target, None

def shared_routes(routes, flags):
    """Remove the two-book alternative explicitly in this ABI experiment."""
    from rb import ir
    from rb.language import Program
    fixed, = [s for tag, s in routes if tag == 11 and s not in flags["group_input_strides"]
              and len(Program(ir.encode(s)).accounts) == 7]
    return ([(tag, s) for tag, s in routes if s != fixed],
            dict(flags, trailing_inputs=flags["trailing_inputs"]-{fixed}))


def standalone(check, flags, args, wind, reference):
    """The linked one-market variant has a wider contract and stays separate."""
    source, = flags["group_input_strides"]
    opts = dict(decode_first=True, compact_scan=True, typed_ranges=True, register_alloc=True,
                group_wire_bounds=True, group_input_strides={source: 18}, trailing_inputs={source},
                record_bounds=True, compact_predicates=True, owner_before_size=True,
                errors={k: v for k, v in flags["errors"].items() if not k.startswith(("target.", "alias."))})
    routes = [(11, source)]
    image = check.bundle(routes, **opts)
    checked = check.check_bundle(routes, image, reads=True, **opts)
    cases, excluded = lean_group.replay_orders(args, wind_down(wind, single=True), image, reference)
    require(not excluded and len(cases) == 4, "missing single-market probe")
    return dict(sha256=checked["elf_sha256"], size=len(image), cases=cases)


def measure(check, routes, flags, linked, rows, observed, replay, reference, inventory, compare, control):
    from scale.matrix import lean_permissions
    from scale.matrix.lean_profiles import delta

    args, = (a for a, *_ in observed if a[0] == "paired open")
    opened, = (a for a, *_ in observed if a[0] == "trade open")
    wind, = (a for a, *_ in observed if a[0] == "trade wind down close")
    candidate, config = shared_routes(routes, flags)
    image = check.bundle(candidate, **config)
    audit = check.check_bundle(candidate, image, reads=True, **config)
    original = {h["ir_sha256"]: h for h in linked["handlers"]}
    retained = {h["ir_sha256"]: h for h in audit["handlers"]}
    removed, = original.keys()-retained.keys()
    require(retained.keys() < original.keys() and original[removed]["selectors"] == [11]
            and not original[removed]["group_passes"]
            and inventory(dict(handlers=[original[k] for k in retained])) == inventory(audit)
            and len(image) < control["size"], "unexpected shared dispatch layout")
    copies = [r.copy() for r in rows]
    agreement = compare(copies, observed, replay, [image, reference])
    costs = [r["owner_cu"] for r in copies]
    permissions, strict = lean_permissions.measure(
        check, candidate, config, audit, rows, observed, replay, reference, inventory, costs)
    # Complete the factorial comparison. Keep the fixed handler and change
    # only the terminal CPI policy. Reuse the actual verified images.
    fixed, direct = lean_permissions.measure(
        check, routes, flags, linked, rows, observed, replay, reference, inventory, control["original_cu"])

    def trade_probes(elf):
        lifecycle = tr.measure_lifecycle(args, replay, elf, reference)
        arity, oversized = tr.boundary(args, elf, reference, extended=True)
        additional, excluded = lean_group.histories(args, (opened[1][0], opened[3]), elf, reference)
        require(oversized == control["oversized"] and excluded == control["excluded"], "packet boundary drift")
        return lifecycle, arity, additional

    fixed["lifecycle"], fixed["arity"], fixed["trades"] = trade_probes(direct)
    lifecycle, arity, additional = trade_probes(strict)
    changes = {}
    for key, trials in (("lifecycle", lifecycle), ("arity", arity), ("additional", additional)):
        prior = control[key]
        require(all((a["initial_sha256"], a["tx_sha256"], a["lean_cu"]) ==
                    (b["initial_sha256"], b["tx_sha256"], b["lean_cu"])
                    for a, b in zip(prior, trials, strict=True)), (key, "probe drift"))
        changes[key] = delta([r["rootbit_cu"] for r in prior], [r["rootbit_cu"] for r in trials])
    probes = [*competing(args), *asymmetric(args), *wind_down(wind)]
    extended, over = lean_group.replay_orders(args, probes, strict, reference)
    require(not over and len(extended) == 36 and len({
        (r["initial_sha256"], r["tx_sha256"]) for r in extended}) == 36, "missing signed probe")
    return dict(sha256=audit["elf_sha256"], size=len(image), removed=removed, original_cu=costs,
                change=delta(control["original_cu"], costs), exact=agreement["exact"],
                readonly=agreement["readonly"],
                permissions=permissions, fixed_permissions=fixed, lifecycle=lifecycle, arity=arity, additional=additional,
                extended=extended, changes=changes, single=standalone(check, flags, args, wind, reference))


def markdown(control):
    from scale.matrix import lean_permissions
    data = control["shared"]
    step = data["change"]
    policy = data["permissions"]
    fixed = data["fixed_permissions"]
    lines = ["### Sharing two-market and variable-market execution", "",
             f'Keeping the fixed route with terminal permissions gives {fixed["exact"]} exact matches, '
             f'{fixed["size"]:,} bytes and {sum(fixed["original_cu"]):,} CU. '
             'See the profile review for comparisons under the same error policy.', "",
             f'The same group code covers two or more markets. The linked image shrinks from '
             f'{control["size"]} to {data["size"]} bytes. In the original 866 histories '
             f'{step["lower"]} cost less and {step["higher"]} cost more ({step["delta"]:+d} CU).',
             "The next table includes the separate permission policy and compares against exact dispatch. "
             "These signed probes are outside the frozen ranking.", "",
             "| Cohort | Cases | Lower | Higher | CU change |",
             "|---|---:|---:|---:|---:|"]
    for name, r in data["changes"].items():
        lines.append(f'| {name} | {r["cases"]} | {r["lower"]} | {r["higher"]} | {r["delta"]:+d} |')
    lines.extend(["", "Also checked nine competing capacity errors, twelve histories with asymmetric slots "
                  "and fifteen wind-down cases including late rollback on the same linked image. "
                  "The one-market gain-only experiment runs separately. Its four matching probes "
                  "do not replace the linked single-market exclusions.", "",
                  *lean_permissions.markdown(policy)])
    return lines
