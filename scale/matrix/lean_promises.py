"""Separate sampled trade promises from a proved collateral model and from CU scoring."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

from scale.matrix import lean


# Ordered signed inputs, including the two wire-size probes. No measured CU.
TRADE_INPUTS = "89a067c94caaf786fffe28fb87ab588dfcb07fc4ad5b985b8589c2be99960538"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def trading_digest(trading):
    fields = {"lifecycle": ("quantity", "cash", "short_side", "instructions"),
              "arity": ("markets", "requested", "prior", "wire_bytes"),
              "oversized": ("markets", "requested", "prior", "wire_bytes")}
    inputs = [[name, row["initial_sha256"], row["tx_sha256"], *(row[k] for k in keys)]
              for name, keys in fields.items() for row in trading[name]]
    return sha256(json.dumps(inputs, separators=(",", ":")).encode()).hexdigest()


def prove_balance():
    """Rebalance one owner's free and locked cash at fixed prices, without fees."""
    import z3 as z

    a, b, free, old = z.Ints("size_a size_b free old")
    held = (a+124)/125 + (b+124)/125
    required = (19*a+499)/500 + (19*b+499)/500
    maximum = 2**64 - 1
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(a >= 0, b >= 0, a <= 10**9, b <= 10**9, free >= 0, old >= 0,
               free+old <= maximum, free+old >= required)
    require(solver.check() == z.sat, "empty or inconclusive balance domain")
    new = z.If(held > old, free-(held-old), free+(old-held))
    solver.add(z.Or(held < 0, held > required, new < 0, new > maximum,
                    new+held != free+old))
    require(solver.check() == z.unsat, "balance obligation failed or inconclusive")
    return dict(scope="integer model only", obligation="u64 bounds and free + locked conserved",
                result="proved", solver=z.get_version_string())


def totals(rows):
    for row in rows:
        require(all(type(row[k]) is int and row[k] > 0 for k in ("rootbit_cu", "lean_cu")), "bad CU")
    return dict(count=len(rows), rootbit=sum(r["rootbit_cu"] for r in rows),
                lean=sum(r["lean_cu"] for r in rows),
                higher=sum(r["rootbit_cu"] > r["lean_cu"] for r in rows))


def lifecycle(rows):
    """Each funded increase has two identical signed messages with different collateral."""
    groups = defaultdict(dict)
    for r in rows:
        q, side, length = r["quantity"], r["short_side"], r["instructions"]
        # Independent ceiling at 380 bps per leg, before summing.
        needed = sum(-(-19*x // 500) for x in (q, q+1))
        require(r["cash"] == needed and (length, side) not in groups[q], "wrong cash or duplicate")
        groups[q][length, side] = r
        failure = 1 if side else 4 if length == 5 else None
        require(r["failure"] == failure, "unexpected failure index")
    require(groups, "missing lifecycle")
    for group in groups.values():
        require(group.keys() == {(2, 0), (2, 1), (2, 2), (3, 0), (4, 0), (5, 0)}, "incomplete series")
        trio = [group[2, side] for side in range(3)]
        require(len({r["tx_sha256"] for r in trio}) == 1
                and len({r["initial_sha256"] for r in trio}) == 3, "unpaired threshold cases")
    counts = Counter(r["failure"] for r in rows)
    return dict(increases=len(groups), deficits=counts[1], repeat_close=counts[4],
                commits=totals([r for r in rows if r["failure"] is None]),
                rollbacks=totals([r for r in rows if r["failure"] is not None]))


def wider(rows):
    """Keep every counterexample to the larger Works domain out of cost comparisons."""
    gaps = []
    for i, r in enumerate(rows):
        root = r["rootbit_invalid_argument_at"]
        ref = r["lean_invalid_argument_at"]
        failure = int(r["prior"])
        require(root == (failure if r["markets"] > 2 else None)
                and ref == (failure if r["requested"] > 8 else None), "market support changed")
        if root != ref:
            gaps.append(dict(index=i, markets=r["markets"], active=r["requested"],
                             failed_at=root, tx_sha256=r["tx_sha256"]))
    return dict(cases=len(rows), differences=len(gaps),
                only_two_active=sum(g["active"] == 2 for g in gaps), counterexamples=gaps)


def profile_costs(profiles):
    """Require the same participants, state, signed message and oracle at every step."""
    stages = []
    previous = None
    require([p["name"] for p in profiles] == ["packed", "wide", "clear", "ratios"], "missing trade stage")
    for p in profiles:
        rows = p["trading"]["lifecycle"] if p["name"] == "ratios" else p["trade_lifecycle"]
        measured = lifecycle(rows)
        lower = 0
        if previous is not None:
            for old, new in zip(previous, rows, strict=True):
                require({**old, "rootbit_cu": new["rootbit_cu"]} == new, "changed trade receipt")
                require(new["rootbit_cu"] <= old["rootbit_cu"], "trade CU regression")
                lower += new["rootbit_cu"] < old["rootbit_cu"]
        stages.append(dict(policy=p["name"], elf_bytes=p["size"], elf_sha256=p["sha256"],
                           commit_cu=measured["commits"]["rootbit"], rollback_cu=measured["rollbacks"]["rootbit"],
                           cheaper=lower if previous is not None else None))
        previous = rows
    return stages


def report(data):
    lean.matrix_row(data, data["revision"])
    linked = data["linked_profiles"][-1]
    trades = linked["trading"]
    require(trading_digest(trades) == TRADE_INPUTS, "changed trade inputs")
    rows = [dict(r, rootbit_cu=cu) for r, cu in zip(data["cases"], linked["original_cu"], strict=True)]
    strict = [r for r in rows if r["strict"]]
    summary = totals(strict)
    expected = linked["comparison"]["strict"]
    require((summary["count"], summary["rootbit"], summary["lean"], summary["higher"])
            == (expected["cases"], expected["rootbit"], expected["lean"], expected["higher"]),
            "linked cost mismatch")
    exact = len(rows) - sum(r["group"] == "readonly" for r in rows)
    require(exact == data["ownership"]["exact"], "inconsistent owner-first count")
    missing = ["trade no buyer", "trade no seller", "paired seller does not sign"]
    rejected = [r["label"] for r in strict if r["tags"] == [11] and r["failure"] == 0]
    require(all(rejected.count(label) == 1 for label in missing), "missing owner checks")
    paired, wider_works = lifecycle(trades["lifecycle"]), wider(trades["arity"])
    claims = dict(
        OnlyIf=dict(status="sampled", missing_signatures=len(missing), deficits=paired["deficits"]),
        Works=dict(status="sampled within two markets", funded=paired["commits"]["count"],
                   wider_domain="contradicted", counterexamples=wider_works["differences"]),
        Effect=dict(status="sampled", late_rollbacks=paired["rollbacks"]["count"],
                    account_checks="upstream replay", whole_elf_proved=False))
    return dict(revision=data["revision"], core=lean.CORE, port=lean.PORT, reference=lean.LEAN_SHA,
                linked_sha256=linked["sha256"], linked_bytes=linked["size"],
                reference_bytes=data["reference_bytes"], scored=summary, linked_matches=exact,
                readonly=len(rows)-exact, unsupported=data["unsupported_trades_unscored"],
                evidence="sampled in LiteSVM, no universal ELF promise",
                promises=claims, only_if_signature_rejections=missing, paired=paired,
                trade_stages=profile_costs(data["linked_profiles"][-4:]),
                wider_works=wider_works, balance=prove_balance())


def markdown(d):
    p, w = d["paired"], d["wider_works"]
    lines = ["### Direct trade promises on the pinned reference", "",
             f'Lean Core {d["core"][:7]} and linked Rootbit {d["linked_sha256"]}. '
             f'ELF sizes {d["reference_bytes"]} and {d["linked_bytes"]} bytes respectively.',
             "", "| Promise | Signed sample evidence |", "|---|---|",
             f'| OnlyIf | {len(d["only_if_signature_rejections"])} missing-signature rejections '
             f'and {p["deficits"]} one-unit deficits across both owners |',
             f'| Works | {p["commits"]["count"]} funded two-market histories commit |',
             f'| Effect | The replay checks account state and fees, including {p["rollbacks"]["count"]} '
             f'late rollbacks of which {p["repeat_close"]} follow repeated closes |', "",
             f'Wider Works fails in {w["differences"]} of {w["cases"]} market-count probes. '
             f'{w["only_two_active"]} differences occur with only two active positions. '
             'The first extra supplied market already changes acceptance.', "",
             "Z3 proves that the fixed-price, zero-fee integer model preserves each funded owner’s "
             "free plus locked cash within u64 bounds. No universal handler or ELF guarantee follows.", "",
             "| Cohort | Cases | Rootbit CU | Lean CU | Rootbit higher |",
             "|---|---:|---:|---:|---:|---:|"]
    for name, r in (("Original strict matches", d["scored"]), ("Extra paired commits", p["commits"]),
                    ("Extra paired rollbacks", p["rollbacks"])):
        lines.append(f'| {name} | {r["count"]} | {r["rootbit"]} | {r["lean"]} | {r["higher"]} |')
    lines.extend(["", f'{d["linked_matches"]} exact matches on the linked build include the additional '
                  f'absent records. {d["readonly"]} read-only CPI differences and {d["unsupported"]} '
                  'unsupported trades remain. Only the original strict cohort enters the comparison. '
                  'Extra paired costs are diagnostic. All executions assume sufficient compute.', ""])
    lines.extend(["The same 48 extra histories across linked policies. Savings count whole transactions "
                  "relative to the preceding stage.", "",
                  "| Stage | ELF bytes | Commit CU | Rollback CU | Cheaper |",
                  "|---|---:|---:|---:|---:|"])
    for s in d["trade_stages"]:
        lower = s["cheaper"] if s["cheaper"] is not None else "-"
        lines.append(f'| {s["policy"]} | {s["elf_bytes"]} | {s["commit_cu"]} | {s["rollback_cu"]} | {lower} |')
    return "\n".join(lines)+"\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    raw = (out/"lean-scan.json").read_bytes()
    result = report(json.loads(raw))
    result["scan_sha256"] = sha256(raw).hexdigest()
    (out/"lean-promises.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf8")
    (out/"lean-promises.md").write_text(markdown(result), encoding="utf8")
