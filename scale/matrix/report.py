"""Portable evidence. Keep success costs, rejection costs and old runs distinct."""
import csv
from collections import Counter
from html import escape
import json
from pathlib import Path
from statistics import mean


def delta(a, b):
    return f"{b-a:+,} ({(b-a)/a:+.2%})" if a else "n/a"


def totals(rows, key):
    return sum(r[key] for r in rows)


def coverage(row):
    """Describe the benchmark contract after fixture identity has been computed."""
    count = len(row["cases"])
    if row["number"] == 50:
        selectors = row["selectors"]
        if (count != row["strict_matches"]
                or count + totals(row["differences"], "cases") != row["histories"]):
            raise ValueError("only strict Lean matches may enter the matrix")
        return dict(kind="Percolator Lean Core", case_count=count, evidence="Pinned Lean ELF and state model",
                    limits=f'{len(selectors["partial"])} partial and {len(selectors["missing"])} missing selectors',
                    lean_ok=sum(c["lean_cu"] for c in row["cases"] if c["success"]),
                    lean_fail=sum(c["lean_cu"] for c in row["cases"] if not c["success"]))
    if row["source"]:
        limits = {
            21: "Delegation, frozen accounts and extensions",
            22: "Delegation, frozen accounts and extensions",
            41: "Token account layout and transfer CPI",
            42: "Voter records, veto and execution",
            43: "Validator and referral operations",
            44: "Rate derivation and liquidity state",
            45: "Interest accrual, freshness and transfers",
            46: "Vaults and token transfers",
            47: "Tick traversal and full swaps",
            48: "Order tree, fees and event queue",
        }
        return dict(kind="Protocol model", case_count=count, evidence="Local state and error model",
                    limits=limits.get(row["number"], "Upstream ABI and full protocol replay"))
    return dict(kind="Local contract", case_count=count, evidence="Local state and error model",
                limits="Multi-account flows and CPI")


def groups(rows):
    for lo, hi, name in ((1, 20, "Simple"), (21, 40, "State and batches"),
                         (41, 49, "Protocol models"), (50, 50, "Percolator Lean Core")):
        part = [r for r in rows if lo <= r["number"] <= hi]
        if part:
            yield [name, len(part), *(delta(totals(part, "base_"+k), totals(part, "test_"+k))
                                     for k in ("bytes", "ok", "fail")),
                   sum(r["slower"] for r in part)]


def table(headers, items):
    return "\n".join("| " + " | ".join(map(str, r)) + " |"
                     for r in [headers, ["---"] * len(headers), *items])


def sections(data):
    rows = data["rows"]
    yield "Change by workload family", ["Family", "N", "Δ ELF bytes", "Δ success CU",
                                          "Δ rejection CU", "Slower calls"], list(groups(rows))
    values = []
    for r in rows:
        cols = [r["number"], r["name"], f'{r["success"]} / {r["rejected"]}']
        for key in ("bytes", "ok", "fail"):
            cols.append(f'{r["base_"+key]:,} → {r["test_"+key]:,}')
        change = r.get("since")
        cols.extend([r["decision"], r["slower"],
                     " / ".join(f"{change[k]:+,}" for k in ("test_bytes", "test_ok", "test_fail"))
                     if change else "—", r.get("prior_slower", "—"), r.get("prior_max_increase", "—")])
        values.append(cols)
    yield "Rootbit control → candidate", ["ID", "Program", "OK / rejected", "ELF bytes", "Success CU",
                                      "Rejection CU", "Decision", "Slower calls", "Prior Δ B / OK / reject",
                                      "Slower vs prior", "Worst prior increase (CU)"], values
    inventory = []
    for row in rows:
        info = coverage(row)
        inventory.append([row["number"], row["name"], row["scope"], info["case_count"],
                          info["kind"], info["evidence"], info["limits"]])
    yield "Implementation scope", ["ID", "Program", "Tested operation", "Cases", "Kind",
                                    "Evidence", "Outside coverage"], inventory
    if rows and rows[-1]["number"] == 50:
        port = rows[-1]
        info = coverage(port)
        comparison = []
        for key, label in (("base", "Rootbit control"), ("test", "Rootbit candidate")):
            deltas = [c[key+"_cu"] - c["lean_cu"] for c in port["cases"]]
            comparison.append([label, *(format(port[key+"_"+k], ",") for k in ("bytes", "ok", "fail")),
                               sum(d < 0 for d in deltas), deltas.count(0), sum(d > 0 for d in deltas)])
        comparison.append(["Lean Core reference", f'{port["lean_bytes"]:,}', f'{info["lean_ok"]:,}',
                           f'{info["lean_fail"]:,}', "-", "-", "-"])
        yield "Percolator Lean Core · strict matches only", [
            "Build", "Full ELF bytes", "Success CU", "Rejection CU", "Calls below Lean CU",
            "Tied calls", "Calls above Lean CU"], comparison
    if data["auxiliary"]:
        live = data["auxiliary"]["live"]
        by_name = {name: [r for r in live if r["name"] == name] for name in ("Rootbit v4", "sBPF assembly")}
        results = []
        for left, right in zip(*by_name.values(), strict=True):
            results.append([left["group"], left["size"], right["size"], left["mean"], right["mean"]])
        results.append(["Total bytes / mean CU", *(totals(rr, "size") for rr in by_name.values()),
                        *(round(mean(r["mean"] for r in rr), 2) for rr in by_name.values())])
        yield "Separate live comparison · 8 programs, 224 valid inputs and 64 rejection controls per build", [
            "Program", "Rootbit B", "Assembly B", "Rootbit mean CU", "Assembly mean CU"], results
    if data["catalog"]:
        cat = data["catalog"]
        old = (data["auxiliary"] or {}).get("historical_mean_cu", {})
        profiles = []
        for p in cat["profiles"]:
            ident = p["archive_id"]
            def display(value):
                return "—" if value is None else f"{value:,.2f}"
            profiles.append([p["name"], p["category"], display(old.get(ident)),
                             *(display(cat[k]["metrics"].get(ident, {}).get("mean"))
                               for k in ("archive", "signed_archive"))])
        yield "Archive only · mean CU across different historical benchmarks", [
            "Implementation", "Category", "0.9 kernels (224)", "3.4 finance (140k)", "3.4 signed (40k)"], profiles


def intro(data):
    rows = data["rows"]
    yield f'Rootbit v4 · {len(rows)} / 50 workloads · {data["revision"]}'
    if data["errors"]:
        yield "INCOMPLETE · Failed checks " + ", ".join(data["errors"]) + ". See matrix.json and job log."
    yield (f'{sum(r["decision"] == "improved" for r in rows)} improved · '
           f'{sum(r["decision"] == "flat" for r in rows)} unchanged · '
           f'{sum(r["decision"] == "retain" for r in rows)} retain control · '
           f'{totals(rows, "success"):,} successes and {totals(rows, "rejected"):,} rejections per profile.')
    yield (f'Python {data["python"]} · solders {data["solders"]} · Prior report '
           + (data["previous"] or "unavailable") + ". A dash means unavailable or changed inputs.")
    comparable = [r for r in rows if "prior_slower" in r]
    if comparable:
        yield (f'Compared with the previous candidate on {len(comparable)} matching programs. '
               f'{totals(comparable, "prior_slower")} calls consumed more CU. '
               'Inspect prior_regressions in matrix.json for the individual inputs.')
    yield ("Each row compares the same cases in two builds. A gain requires a smaller ELF or a faster call, "
           "with no larger ELF or slower sampled call. Decisions describe this sample only. "
           "The tables show raw measurements, including regressions. CU columns sum the included transactions.")
    counts = Counter(coverage(r)["kind"] for r in rows)
    if counts:
        yield ("Workloads measured in this run · "
               + " · ".join(f"{kind} {count}" for kind, count in counts.items())
               + ". Counts describe benchmark coverage. Full protocol parity remains unverified.")
    if counts["Protocol model"]:
        yield ("Protocol models test selected rules in a local account layout. "
               "Source links identify those rules. The upstream programs are not replayed here.")
    if any(r["number"] < 50 for r in rows):
        yield "Rows 1–49 compare Rootbit with typed ranges and word proofs off and on."
        measured = [r for r in rows if "word_cu_saved" in r["verification"]]
        if measured:
            yield (f'With ranges already on, word proofs change the ELF for '
                   f'{sum(r["verification"]["ranges_only_sha256"] != r["test_sha256"] for r in measured)} '
                   f'of {len(measured)} local workloads and save '
                   f'{sum(sum(r["verification"]["word_cu_saved"]) for r in measured)} sampled CU.')
    if rows and rows[-1]["number"] == 50:
        port = rows[-1]
        selectors = port["selectors"]
        yield ("Row 50 uses the pinned Rootbit build as its control. The candidate adds compact scan and "
               "the three scalar options plus word proofs. The separate Lean comparison ranks only matching histories. "
               "The full ELF sizes reflect different functionality. Rust V16 is a separate historical control.")
        yield (f'Percolator Lean Core · {len(selectors["tested"])}/{selectors["total"]} selectors tested, '
               f'{coverage(port)["limits"]}. {port["strict_matches"]}/{port["histories"]} strict matches. '
               "Excluded from the CU comparison · "
               + " · ".join(f'{d["condition"]} ({d["cases"]})' for d in port["differences"]) + ".")
        v = port["verification"]
        yield ("Percolator verification · " + json.dumps(v, sort_keys=True, ensure_ascii=False))
    yield ("The auxiliary comparison replays checked-in kernels independently of the 50. "
           "Compare implementations within a single archive column only. Each historical Rootbit value belongs "
           "to that release. Frameworks and libraries can share a language. Missing measurements remain blank.")


def html(data):
    template = Path(__file__).with_name("report.html").read_text(encoding="utf8")
    def cell(value):
        return escape(str(value))
    def anchor(label, source):
        if source.startswith("https://"):
            return f'<a href="{cell(source)}" rel="noreferrer">{cell(label)}</a>'
        return cell(label)
    array = list(intro(data))
    parts = [f"<h1>{cell(array[0].split(' · ')[1])}</h1>",
             f'<code>{cell(data["revision"])}</code>']
    for line in array[1:]:
        if line.startswith("Percolator verification"):
            details = json.dumps(data["rows"][-1]["verification"], indent=2)
            parts.append(f"<details><summary>Percolator verification</summary><pre>{cell(details)}</pre></details>")
        else:
            parts.append(f"<p>{cell(line)}</p>")
    for n, (title, headers, entries) in enumerate(sections(data)):
        parts.append(f'<h2 id="title{n}">{cell(title)}</h2>')
        if title.startswith("Percolator Lean Core"):
            parts.append('<p><a href="lean-scan.md">Direct Lean comparison and replay limits</a></p>')
        if n == 1:
            parts.append('<input id="filter" type="search" placeholder="Find a program, operation or decision" '
                         'aria-label="Filter programs and implementation scope" aria-controls="t1 t2">'
                         '<output id="matches" for="filter"></output>')
        parts.append(f'<div class="frame" role="region" tabindex="0" aria-labelledby="title{n}">'
                     f'<table id="t{n}" aria-labelledby="title{n}"><thead><tr>')
        parts.extend(f'<th scope="col">{cell(h)}</th>' for h in headers)
        parts.append("</tr></thead><tbody>")
        for i, entry in enumerate(entries):
            fields = [cell(x) for x in entry]
            if n == 1:
                r = data["rows"][i]
                fields[1] = anchor(r["name"], r["source"]) + f'<small>{cell(r["scope"])}</small>'
                if "compute" in r:
                    metrics = []
                    for key, item in r["compute"].items():
                        metrics.append(f'{key:10} {item["median"]:>9,} {item["p95"]:>9,} {item["maximum"]:>9,}')
                    if "base_profile" in r and "test_profile" in r:
                        for name in ("stack_loads", "stack_stores", "local_calls", "syscalls"):
                            metrics.append(f'{name:15} {r["base_profile"][name]:,} → {r["test_profile"][name]:,}')
                    fields[1] += ('<details><summary>CU and code</summary><pre>CU            median       p95   maximum\n'
                                  + cell("\n".join(metrics)) + '</pre></details>')
                fields[6] = f'<b class="{cell(r["decision"])}">{fields[6]}</b>'
            if title.startswith("Archive"):
                fields[0] = anchor(entry[0], data["catalog"]["profiles"][i]["source"])
            parts.append("<tr>" + "".join(f"<td>{value}</td>" for value in fields) + "</tr>")
        parts.append("</tbody></table></div>")
    return template.replace("<!--matrix-->", "\n".join(parts))


def save(out, data):
    def write(name, text):
        (out / name).write_text(text + "\n", encoding="utf8")
    detailed = [dict(row, **coverage(row)) for row in data["rows"]]
    write("matrix.json", json.dumps(dict(data, rows=detailed), indent=2))
    snapshot = dict(revision=data["revision"], rows=[])
    for row in data["rows"]:
        brief = {k: row[k] for k in ("number", "fixture", "test_bytes", "test_ok", "test_fail")}
        brief["costs"] = [c["test_cu"] for c in row["cases"]]
        snapshot["rows"].append(brief)
    write("snapshot.json", json.dumps(snapshot, separators=(",", ":")))
    with (out / "matrix.csv").open("w", encoding="utf8", newline="") as handle:
        fields = ["number", "name", "scope", "path", "source", "success", "rejected",
                  "base_bytes", "test_bytes", "base_ok", "test_ok", "base_fail", "test_fail",
                  "slower", "max_increase", "decision", "prior_slower", "prior_max_increase",
                  "base_sha256", "test_sha256", "case_count", "kind", "evidence", "limits",
                  "lean_bytes", "lean_ok", "lean_fail", "lean_sha256", "histories", "strict_matches"]
        writer = csv.DictWriter(handle, fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(detailed)
    lines = list(intro(data))
    lines[0] = "# " + lines[0]
    for title, headers, entries in sections(data):
        lines.extend(["## " + title, table(headers, entries)])
        if title.startswith("Percolator Lean Core"):
            lines.append("[Direct Lean comparison and replay limits](lean-scan.md)")
    write("summary.md", "\n\n".join(lines))
    write("Rootbit-50-Report.html", html(data))
