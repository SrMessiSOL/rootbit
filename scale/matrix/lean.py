"""Check the pinned Lean Core control for row 50 using fresh local wallets.

Keep the historical Rust V16 control unchanged. Only run the existing checker
from its clean, pinned checkout with the current Rootbit sources. Require both
images, all successful groups, rollbacks and the exact known differences.
An incomplete run or changed reference must fail instead of reporting progress.
Count selector support separately from matching signed histories. No binary
or generated port belongs in these reports.
"""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
PORT = "16bd9ce6a71fe35dffa620a9dc89e2e1394b1f0c"
CORE = "54c7ebe641d4ea6b3f3f0e343fb0c023d74c83cd"
ROOTBIT_SHA = "87d1cb4bdf1f8c79edbc48be234c1eeb07422dbb2433760334c25110e3c82ba5"
LEAN_SHA = "02ac408ab31285572d2da7a64c628ac7b5432a99470f1c15376c1e3853fc26bf"
# Ordered success labels from the pinned suite, joined with LF without the final LF.
LABELS_SHA = "f00596e2ef7f884c8c54d8e9be477349a309d7768a1b7784614bec9c8360c680"
# Stable across clean processes, including the 36 known error differences.
INPUTS_SHA = "275184b795b55286bc582e3da482453ce835c79a7b2b52110512e1418f86b715"
GROUPS = (
    ("Markets and portfolios", 160, 310),
    ("Oracle", 63, 23),
    ("Refresh", 36, 22),
    ("Direct trade subset", 70, 42),
    ("Linked histories", 6, 2),
    ("Liquidation and recovery", 26, 24),
    ("Direct trade arity and paired markets", 25, 21),
)
HEADER = (
    "Model invariants: deposit, payout, collateral, position bounds, release and claim, "
    "oracle residual, refresh priority, eight resolutions, 1,500 market steps",
    f"Rootbit 174648 bytes, SHA256 {ROOTBIT_SHA}, one lookup, three owned passes, "
    "41 dynamic write sites and 93 scalar read sites checked",
    f"Lean 265912 bytes, SHA256 {LEAN_SHA}",
    "Successful transactions, CU by implementation (Rootbit, Lean)",
)
FOOTER = (
    "386 commits, 444 rollbacks against the independent acceptance/state model",
    "Lean Core 54c7ebe matched outcomes, accounts, fees, return data and errors in this sample",
    "Exact application logs and SPL transfer instructions matched, including rollback traces",
    "Separate unsupported trade histories, Lean accepts and Rootbit rolls back 3",
    "Separate differences: 14 read-only transfer accounts reject with Rootbit Custom(4) "
    "versus Lean PrivilegeEscalation. 22 absent fixed records reject with Rootbit "
    "InvalidAccountData versus Lean IllegalOwner. No CPI transfer, event or account change.",
)
TABLE = ("| Workload | Cases | Rootbit lower | Rootbit CU | Lean CU |", "|---|---:|---:|---:|---:|")


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


def dirty(path):
    return bool(git(path, "status", "--porcelain=v1", "--untracked-files=all"))


def check_port(port):
    if (Path(git(port, "rev-parse", "--show-toplevel")).resolve() != port
            or git(port, "rev-parse", "HEAD") != PORT or dirty(port)):
        raise ValueError(f"expected a clean percolator-rootbit checkout at {PORT}")


def replay(port):
    check_port(port)
    # Keep the port's own assertions, independent model, ELF pins and VM checks.
    return subprocess.check_output(
        [sys.executable, "-I", "-B", "lean_core/check.py", "--lean-elf",
         "lean_core/fixtures/core-54c7ebe.elf"],
        cwd=port, env=dict(os.environ, ROOTBIT_HOME=str(ROOT)), text=True)


def parse(log):
    """Require the complete ordered transcript, including non-matching histories."""
    lines = iter(line for line in log.splitlines() if line)

    def expect(*expected):
        for value in expected:
            actual = next(lines, None)
            if actual != value:
                raise ValueError(f"Lean Core evidence drift. Expected {value!r}, got {actual!r}")

    expect(*HEADER)
    labels, success = [], []
    for _, count, _ in GROUPS:
        costs = []
        for _ in range(count):
            label, a, b = next(lines, "").rsplit(" ", 2)
            if min(int(a), int(b)) <= 0:
                raise ValueError("invalid CU")
            labels.append(label)
            costs.append((int(a), int(b)))
        success.append((count, sum(a < b for a, b in costs),
                        sum(a for a, _ in costs), sum(b for _, b in costs)))
    if sha256("\n".join(labels).encode()).hexdigest() != LABELS_SHA:
        raise ValueError("changed signed histories")

    def table(title, total, accepted):
        expect(title, *TABLE)
        rows = []
        for i, (name, ok, failed) in enumerate(GROUPS):
            cells = next(lines, "").split("|")
            if len(cells) != 7 or cells[0] or cells[-1] or cells[1].strip() != name:
                raise ValueError(f"missing Lean Core group {name}")
            values = tuple(map(int, cells[2:-1]))
            count, lower, a, b = values
            if (count != (ok if accepted else failed) or not 0 <= lower <= count
                    or min(a, b) <= 0 or (accepted and values != success[i])):
                raise ValueError(f"inconsistent Lean Core group {name}")
            rows.append(values)
        totals = tuple(map(sum, zip(*rows)))
        expect("| " + " | ".join(map(str, (total, *totals))) + " |")
        return [dict(workload=name, cases=n, rootbit_lower=lower, rootbit_cu=a, lean_cu=b)
                for name, (n, lower, a, b) in zip([g[0] for g in GROUPS]+[total], rows+[totals])]

    accepted = table("## Signed successful histories", "All accepted", True)
    rejected = table("## Signed rollbacks with matching errors", "All rejected", False)
    expect(*FOOTER)
    if next(lines, None) is not None:
        raise ValueError("unexpected additional Lean Core evidence")
    return dict(accepted=accepted, rejected=rejected)


def report(log):
    cases = parse(log)
    revision = git(ROOT, "rev-parse", "HEAD")
    return dict(
        schema=1, revision=revision + ("+local" if dirty(ROOT) else ""),
        port=PORT, lean_core=CORE,
        links=dict(compiler=f"https://github.com/SrMessiSOL/rootbit/tree/{revision}",
                   port=f"https://github.com/SrMessiSOL/percolator-rootbit/tree/{PORT}/lean_core",
                   core=f"https://github.com/aeyakovenko/percolator-lean/blob/{CORE}/Percolator/Core/Program.lean"),
        selectors=dict(total=23, tested=[2, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 16, 17, 21, 22, 24, 25],
                       partial=[11], missing=[0, 15, 19, 23, 26]),
        scope="Pinned Core only. Direct trades cover zero to two markets. The two-market case "
              "requires settled, symmetric positions at the mark without fees. The reference "
              "allows up to 16 markets. No Lean proof transfers to Rootbit. Selector counts "
              "do not measure full equivalence, compute exhaustion behavior or engineering effort.",
        images=dict(rootbit=dict(bytes=174648, sha256=ROOTBIT_SHA), lean=dict(bytes=265912, sha256=LEAN_SHA)),
        histories=869, strict_matches=830,
        differences=[
            dict(cases=14, condition="Read-only transfer account", rootbit="Custom(4)", lean="PrivilegeEscalation"),
            dict(cases=22, condition="Absent fixed record", rootbit="InvalidAccountData", lean="IllegalOwner"),
            dict(cases=3, condition="Three markets, pending settlement or prior side cut",
                 rootbit="Rollback", lean="Success")],
        **cases)


def inputs_digest(rows):
    fields = ("label", "initial_sha256", "tx_sha256", "failure", "group", "tags", "workload")
    ordered = [[r[k] for k in fields] for r in rows]
    return sha256(json.dumps(ordered, separators=(",", ":")).encode()).hexdigest()


def matrix_row(data, revision):
    """Make row 50 comparable only to the same pinned Core inputs."""
    control = data["control_report"]
    if (data["revision"] != revision or control["revision"] != revision
            or data["port"] != PORT or data["core"] != CORE
            or control["port"] != PORT or control["lean_core"] != CORE
            or data["reference"] != LEAN_SHA or data["reference_bytes"] != 265912
            or data["base_sha256"] != ROOTBIT_SHA or data["base_bytes"] != 174648):
        raise ValueError("wrong matrix revision or Lean Core pin")
    cases = []
    rows = data["cases"]
    if (Counter(r["group"] for r in rows) != dict(commit=386, rollback=444, readonly=14, absent=22)
            or data["unsupported_trades_unscored"] != 3
            or control["histories"] != 869 or control["strict_matches"] != 830
            or [d["cases"] for d in control["differences"]] != [14, 22, 3]):
        raise ValueError("incomplete Lean Core evidence")
    if inputs_digest(rows) != INPUTS_SHA:
        raise ValueError("changed Lean Core inputs or outcome groups")
    for n, r in enumerate(rows, 1):
        success = r["group"] == "commit"
        if (r["strict"] is not (r["group"] in ("commit", "rollback"))
                or success != (r["failure"] is None)
                or any(type(r[k]) is not int or r[k] <= 0 for k in ("before", "scalar_cu", "lean_cu"))):
            raise ValueError(f"invalid Lean Core observation {n}")
        if r["strict"]:
            cases.append(dict(label=f'{n:04d} {r["label"]}', success=success, workload=r["workload"],
                              failure=r["failure"], tags=r["tags"], tx_sha256=r["tx_sha256"],
                              initial_sha256=r["initial_sha256"], base_cu=r["before"],
                              test_cu=r["scalar_cu"], lean_cu=r["lean_cu"]))
    # Pin the source and oracle in the fixture, without binding any measured
    # CU or the changing compiler revision. Keep the legacy 49 IDs intact.
    source_digest = sha256(f"{PORT}/{CORE}/{LEAN_SHA}".encode()).hexdigest()
    verified_tags = {tag for c in cases if c["success"] for tag in c["tags"]}
    selectors = control["selectors"]
    if verified_tags != set(selectors["tested"] + selectors["partial"]):
        raise ValueError("selector inventory differs from signed successes")
    verification = dict(port_commit=PORT, lean_core=CORE, signed_matches=len(cases), inputs_sha256=INPUTS_SHA,
                        error_differences=36, unsupported_trades=3)
    return dict(number=50, name="Percolator Lean Core",
                scope="Markets, portfolios, oracles, refresh, partial trading, liquidation and recovery",
                path="lean_core/check.py", source=control["links"]["port"], source_sha256=source_digest,
                selectors=selectors, histories=control["histories"],
                differences=control["differences"], strict_matches=control["strict_matches"],
                base_bytes=data["base_bytes"], base_sha256=data["base_sha256"], base_profile=data["base_profile"],
                test_bytes=data["scalar_bytes"], test_sha256=data["scalar_sha256"], test_profile=data["scalar_profile"],
                lean_bytes=data["reference_bytes"], lean_sha256=data["reference"],
                cases=cases, verification=verification)


def markdown(data):
    selectors = data["selectors"]
    lines = [
        "## Percolator Lean Core signed replay",
        "",
        "Row 50 uses this pinned Lean Core reference. This standalone check "
        "repeats the original Rootbit build with fresh test wallets. "
        "See lean-scan.md for the optimized build on repeatable inputs.",
        "",
        f"Supported selectors in the tested domain **{len(selectors['tested'])}/23**. "
        "Including partial direct trade (11), **18/23** have a successful replay. "
        "Missing **0** DEX initialization, **15** takeover, **19** portfolio closure, "
        "**23** matcher trade and **26** market closure.",
        "",
        data["scope"],
        "",
        "**830/869 strict matches** across state, status, rollback, fees, return data, "
        "application logs and SPL transfers. CU tables cover matching histories only.",
        "",
        "| Other cases | Condition | Rootbit | Lean |",
        "|---:|---|---|---|",
    ]
    for row in data["differences"]:
        lines.append("| {cases} | {condition} | {rootbit} | {lean} |".format(**row))
    for key, title in (("accepted", "Successful histories"), ("rejected", "Rollbacks with matching errors")):
        lines.extend(["", f"### {title}", "", *TABLE])
        lines.extend("| {workload} | {cases} | {rootbit_lower} | {rootbit_cu} | {lean_cu} |".format(**row)
                     for row in data[key])
    lines.extend(["", "### Revisions and images", "",
                  "The two images cover different functionality. Size alone cannot rank the compilers.", ""])
    for label, key, revision in (("Rootbit", "compiler", data["revision"]),
                                 ("Port", "port", PORT), ("Lean Core", "core", CORE)):
        lines.append(f"- [{label} {revision}]({data['links'][key]})")
    for label, image in data["images"].items():
        lines.append(f"- {label} ELF {image['bytes']:,} bytes, SHA-256 {image['sha256']}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = report(replay(args.port.resolve()))
    args.out.mkdir(exist_ok=True, parents=True)
    (args.out / "lean.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
    (args.out / "lean.md").write_text(markdown(data), encoding="utf8")


if __name__ == "__main__":
    main()
