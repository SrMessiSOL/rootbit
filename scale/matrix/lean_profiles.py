"""Keep the two new selectors outside the frozen matrix score."""
from hashlib import sha256


def delta(before, after):
    changes = [b-a for a, b in zip(before, after, strict=True)]
    return dict(cases=len(changes), lower=sum(d < 0 for d in changes),
                higher=sum(d > 0 for d in changes), delta=sum(changes),
                worst=max(changes, default=0))


def single(rows, costs, tag):
    subset = [(r, cu) for r, cu in zip(rows, costs, strict=True)
              if r["strict"] and r["tags"] == [tag] and not r["system_create"]]
    return dict(cases=len(subset), commits=sum(r["group"] == "commit" for r, _ in subset),
                rootbit=sum(cu for _, cu in subset), lean=sum(r["lean_cu"] for r, _ in subset),
                excess=sum(max(0, cu-r["lean_cu"]) for r, cu in subset),
                higher=sum(cu > r["lean_cu"] for r, cu in subset))


def excess_by_path(rows, baseline, costs):
    """Compare positive gaps on identical strict histories, never netting in savings."""
    groups = {}
    for row, before, after in zip(rows, baseline, costs, strict=True):
        if not row["strict"]:
            continue
        old = max(0, before - row["lean_cu"])
        new = max(0, after - row["lean_cu"])
        if not (old or new):
            continue
        path = (tuple(row["tags"]), row["group"], row["system_create"])
        g = groups.setdefault(path, dict(tags=row["tags"], group=row["group"],
                                         system_create=row["system_create"], prior=0, remaining=0,
                                         prior_excess=0, excess=0, worst=0))
        g["prior"] += old > 0
        g["remaining"] += new > 0
        g["prior_excess"] += old
        g["excess"] += new
        g["worst"] = max(g["worst"], new)
    return sorted(groups.values(), key=lambda g: (-g["excess"], -g["prior_excess"]))


def comparison(rows, costs, order):
    """Keep the original strict denominator, even when an error now matches."""
    pairs = list(zip(rows, costs, strict=True))
    regressions = []
    for r, cu in pairs:
        if cu <= r["owner_cu"]:
            continue
        if len(r["tags"]) != 1 or r["tags"][0] in order or r["group"] != "rollback":
            raise ValueError((r["label"], "existing selector regressed"))
        regressions.append(dict(label=r["label"], tags=r["tags"], delta=cu-r["owner_cu"]))
    strict = [(r, cu) for r, cu in pairs if r["strict"]]
    return dict(change=delta([r["owner_cu"] for r in rows], costs), higher=regressions,
                strict=dict(cases=len(strict), rootbit=sum(cu for _, cu in strict),
                            lean=sum(r["lean_cu"] for r, _ in strict),
                            higher=sum(cu > r["lean_cu"] for r, cu in strict),
                            excess=sum(max(0, cu-r["lean_cu"]) for r, cu in strict)))


def measure(check, routes, flags, audit, rows, observed, replay, reference, limits, inventory, compare):
    from scale.matrix import lean_close, lean_market, lean_trading

    order = sorted({tag for tag, _ in routes})
    combined, opts = lean_close.extend(routes, dict(flags, dispatch_order=order))
    combined, opts = lean_market.extend(combined, opts)
    previous = [r["owner_cu"] for r in rows]
    profiles = []
    paired_args, = (args for args, _, _, _ in observed if args[0] == "paired open")
    for name, update in (("append", {}), ("prefix", dict(prefix_loops=True)),
                         ("packed", dict(packed_loads=True)), ("wide", dict(wide_ratio=True)),
                         ("clear", dict(tail_zero=True)),
                         ("ratios", dict(compact_ratios=True))):
        opts.update(update)
        image = check.bundle(combined, **opts)
        linked = check.check_bundle(combined, image, reads=True, **opts)
        original = [h for h in linked["handlers"] if h["selectors"] not in ([19], [26])]
        if inventory(dict(handlers=original)) != inventory(audit):
            raise ValueError("different linked memory inventory")
        effects = {h["selectors"][0]: h["fixed_close"] for h in linked["handlers"] if h["fixed_close"]}
        if (set(effects) != {19, 26} or sha256(image).hexdigest() != linked["elf_sha256"]
                or any((effects[tag]["authority_offset"], effects[tag]["zero_range"],
                        effects[tag]["credit_range"], effects[tag]["public_refund"],
                        effects[tag]["recipient_signer"]) != (offset, [40, end], [72, 80], public, not public)
                       for tag, offset, end, public in ((19, 128, 992, False), (26, 264, 544, True)))):
            raise ValueError("unexpected linked retirement effects")
        copies = [r.copy() for r in rows]
        compare(copies, observed, replay, [image, reference])
        check.trade_limits([image, reference], *limits)
        costs = [r["owner_cu"] for r in copies]
        change = delta(previous, costs)
        if name == "ratios" and len(image) > profiles[-1]["size"]:
            raise ValueError("ratio profile increased the linked image")
        if name != "append" and change["higher"]:
            raise ValueError((name, "cost regression", change))
        portfolios = lean_close.histories(image, reference)
        markets = lean_market.histories(image, reference)
        if profiles:
            for key, current in (("portfolios", portfolios), ("markets", markets)):
                for a, b in zip(profiles[-1][key], current, strict=True):
                    if (a["case"] != b["case"] or a["tx_sha256"] != b["tx_sha256"]
                            or a["before"] != b["before"] or b["rootbit_cu"] > a["rootbit_cu"]):
                        raise ValueError((name, key, b["case"], "case drift or higher CU"))
        profiles.append(dict(name=name, size=len(image), sha256=linked["elf_sha256"], effects=effects,
                             comparison=comparison(rows, costs, opts["dispatch_order"]),
                             change=change, original_cu=costs, portfolios=portfolios, markets=markets,
                             single={str(t): single(rows, costs, t) for t in (11, 13, 17)}))
        if name in ("packed", "wide", "clear"):
            profiles[-1]["trade_lifecycle"] = lean_trading.paired(paired_args, replay, image, reference)
        previous = costs
    packed, = [p["original_cu"] for p in profiles if p["name"] == "packed"]
    profiles[-1]["gaps"] = excess_by_path(rows, packed, costs)
    profiles[-1]["trading"] = lean_trading.measure(observed, replay, image, reference)
    from scale.matrix import lean_group
    profiles[-1]["grouped"] = lean_group.measure(
        check, combined, opts, profiles[-1], rows, observed, replay, reference, inventory, compare, linked)
    return profiles


def markdown(profiles):
    lines = ["### Linked selectors 19 and 26", "",
             "Each line changes one policy relative to the preceding image. The first adds two "
             "selectors after the owner-first table. Deltas cover the original 866 measured "
             "transactions including different errors. The three unsupported trades stay separate. "
             "New cases use the same linked ELF and remain outside the ranking.", "",
             "| Policy | ELF bytes | Lower | Higher | CU change | Direct 19 CU | Direct 26 CU |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for p in profiles:
        c = p["change"]
        lines.append(f'| {p["name"]} | {p["size"]} | {c["lower"]} | {c["higher"]} | {c["delta"]:+d} | '
                     f'{p["portfolios"][0]["rootbit_cu"]} | {p["markets"][0]["rootbit_cu"]} |')
    last = profiles[-1]
    net = last["comparison"]
    c, s = net["change"], net["strict"]
    lines.extend(["", f'{len(last["portfolios"])} portfolio and {len(last["markets"])} market cases '
                  'matched including errors, account state and rollback on each image.',
                  f'Final SHA-256 {last["sha256"]}', "",
                  f'Against owner-first, {c["lower"]} histories cost less, '
                  f'{c["cases"]-c["higher"]-c["lower"]} tie and {c["higher"]} cost more.',
                  *(f'Unknown selector {r["tags"][0]} costs {r["delta"]:+d} CU.' for r in net["higher"]),
                  f'Across the original {s["cases"]} strict matches, Rootbit uses {s["rootbit"]} CU '
                  f'and Lean uses {s["lean"]} CU. The {s["higher"]} higher-cost cases '
                  f'account for {s["excess"]} CU of positive excess.', "",
                  "Single-selector matches in the original strict cohort. Excess sums positive differences against Lean.",
                  "", "| Tag | Cases | Commits | Rootbit CU | Lean CU | Higher | Excess CU |",
                  "|---|---:|---:|---:|---:|---:|---:|"])
    for tag, s in last["single"].items():
        lines.append(f'| {tag} | {s["cases"]} | {s["commits"]} | {s["rootbit"]} | {s["lean"]} | '
                     f'{s["higher"]} | {s["excess"]} |')
    if "gaps" in last:
        lines.extend(["", "Positive CU differences against Lean by exact selector sequence on strict matches. "
                      "Compare packed with the final policy. Count a multi-instruction transaction once.", "",
                      "| Tags | Outcome | System create | Prior higher | Final higher | Prior excess | Final excess | Worst final |",
                      "|---|---|---|---:|---:|---:|---:|---:|"])
        for g in last["gaps"]:
            lines.append(f'| {g["tags"]} | {g["group"]} | {g["system_create"]} | {g["prior"]} | '
                         f'{g["remaining"]} | {g["prior_excess"]} | {g["excess"]} | {g["worst"]} |')
    if "trading" in last:
        from scale.matrix import lean_trading
        lines.extend(["", *lean_trading.markdown(last["trading"])])
    if "grouped" in last:
        from scale.matrix import lean_group
        lines.extend(["", *lean_group.markdown(last["grouped"])])
    return lines
