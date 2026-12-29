"""Group whole-transaction cost differences without assigning CU to internal calls."""
from collections import defaultdict


def breakdown(rows):
    """Count each signed match once, including repeated calls and late failures.

    Group by submitted top-level instructions. Use the supplied order even
    when the VM rejects before reaching the last instruction. A selector
    identifies a wire byte, never a specific internal branch or CPI.
    """
    groups = defaultdict(list)
    for number, row in enumerate(rows, 1):
        if not row["strict"]:
            continue
        tags, create, outcome = tuple(row["tags"]), row["system_create"], row["group"]
        if (not tags or type(create) is not bool or outcome not in ("commit", "rollback")
                or any(t is not None and (type(t) is not int or not 0 <= t <= 255) for t in tags)):
            raise ValueError("invalid Core transaction grouping")
        failure = row["failure"]
        if (outcome == "commit" and failure is not None
                or outcome == "rollback" and not (type(failure) is int and 0 <= failure < len(tags) + create)):
            raise ValueError("inconsistent Core error index")
        groups[create, tags, outcome].append((number, row))

    buckets = []
    for (create, tags, outcome), members in groups.items():
        slower = [(r["scalar_cu"] - r["lean_cu"], n, r) for n, r in members
                  if r["scalar_cu"] > r["lean_cu"]]
        example, delta = None, 0
        if slower:
            # Keep the earliest signed fixture in case of a tie.
            delta, number, r = max(slower, key=lambda item: item[0])
            example = dict(index=number, label=r["label"], tx_sha256=r["tx_sha256"],
                           rootbit_cu=r["scalar_cu"], lean_cu=r["lean_cu"], failure=r["failure"])
        buckets.append(dict(tags=list(tags), system_create=create, group=outcome,
                            multiple=create or len(tags) > 1, cases=len(members),
                            higher=len(slower), excess=sum(d for d, _, _ in slower),
                            worst=delta, example=example))
    return sorted(buckets, key=lambda bucket: (-bucket["excess"], -bucket["worst"]))


def markdown(buckets):
    rows = [b for b in buckets if b["higher"]]
    total = sum(b["cases"] for b in buckets)
    higher = sum(b["higher"] for b in rows)
    multiple = sum(b["higher"] for b in rows if b["multiple"])
    excess = sum(b["excess"] for b in rows)
    lines = ["### Where does the extra compute occur?", "",
             f"Rootbit costs more in {higher} of {total} matching histories. "
             f"Positive differences total {excess} CU. {multiple} of those histories "
             "submit several instructions. The table shows only groups with positive excess. "
             "The JSON includes every group.", "",
             "Tags are submitted in wire order. S means System create, and ? means empty data. "
             "A rejected transaction may stop early. Each row measures entire transactions. "
             "These measurements cannot isolate a handler, check or CPI as the cause.", "",
             "| Tags | Outcome | Higher / cases | Excess CU | Max CU gap | Worst fixture | Rootbit CU | Lean CU |",
             "| --- | --- | ---: | ---: | ---: | --- | ---: | ---: |"]
    for b in rows:
        tags = (["S"] if b["system_create"] else []) + ["?" if t is None else str(t) for t in b["tags"]]
        ex = b["example"]
        label = ex["label"].replace("|", r"\|").replace("\n", " ")
        lines.append(f'| {", ".join(tags)} | {b["group"]} | {b["higher"]} / {b["cases"]} | '
                     f'{b["excess"]} | {b["worst"]} | #{ex["index"]} {label} | '
                     f'{ex["rootbit_cu"]} | {ex["lean_cu"]} |')
    return lines
