"""Fail on mismatched receipts before emitting any performance comparison."""
import json
import sys
from pathlib import Path
from statistics import median

NAMES = ["full", "rootbit", "native", "anchor", "candy", "hidden"]
SIZES = [1, 2, 4, 8]
CASES = ["buy", "edge", "limit", "short", "supply", "paused"]


def index(report):
    rows = {(r["n"], r["case"], r["sample"], r["split"]): r for r in report["rows"]}
    expected = {(n, c, i, False) for n in SIZES for c in CASES
                for i in range(5 if c == "buy" else 1)}
    oversized = {key for key in expected if rows[key]["parts"][0]["status"] == "oversize"}
    assert set(rows) == expected | {(*k[:3], True) for k in oversized}
    assert len(rows) == len(report["rows"])
    for (n, case, _, split), row in rows.items():
        parts = row["parts"]
        if parts[0]["status"] == "oversize":
            assert n == 8 and report["kind"] in ("candy", "hidden") and parts[0]["min_bytes"] > 1232
            continue
        assert all(p["bytes"] <= 1232 for p in parts)
        if case in ("buy", "edge"):
            assert row["completed"] == n and all(p["status"] == "ok" for p in parts)
            assert sum(p["paid"] for p in parts) == n * 100_000_000_000
        else:
            assert parts[-1]["status"] == "rejected"
            assert row["completed"] == (4 if split and case != "paused" else 0)
    return rows


def costs(parts, field):
    return sum(p[field] for p in parts)


def main(folder):
    reports = {k: json.loads((Path(folder) / (k + ".json")).read_text()) for k in NAMES}
    assert all(k == v["kind"] for k, v in reports.items())
    rows = {k: index(report) for k, report in reports.items()}
    for key, reference in rows["full"].items():
        original, = reference["parts"]
        for k in ["rootbit", "native", "anchor"]:
            part, = rows[k][key]["parts"]
            for field in original.keys() | part.keys():
                if field != "cu":
                    assert part[field] == original[field], (k, key, field, part[field], original[field])

    print("# Rootbits paid mint")
    print("\nAll custom signed packets, CPI traces, fees, errors and state digests agree.")
    print("Five new wallets per size. CU median [min, max]. All money columns in lamports.")
    print("Debit includes fees and asset and counter funding. Token price is separate.\n")
    print("| NFTs | implementation | CU | CU/NFT | signed bytes | signatures | fee | debit | token transfers |")
    print("|---:|---|---:|---:|---:|---:|---:|---:|---:|")
    for n in SIZES:
        for name in NAMES:
            split = (n, "buy", 0, True) in rows[name]
            if split:
                big, = rows[name][n, "buy", 0, False]["parts"]
                print(f"| {n} | {name} atomic | unavailable | — | {big['bytes']} (min {big['min_bytes']}) |"
                      f" {big['signatures']} | — | — | — |")
            samples = [rows[name][n, "buy", i, split]["parts"] for i in range(5)]
            units = [costs(s, "cu") for s in samples]
            parts = samples[0]
            for f in ("bytes", "fee", "signatures", "payments", "debit"):
                assert len({costs(s, f) for s in samples}) == 1
            label = name + (" 4+4" if split else "")
            sizes = "+".join(str(p["bytes"]) for p in parts)
            print(f"| {n} | {label} | {median(units)} [{min(units)}, {max(units)}] | "
                  f"{median(units)/n:.1f} | {sizes} | {costs(parts,'signatures')} | "
                  f"{costs(parts,'fee')} | {costs(parts,'debit')} | {costs(parts,'payments')} |")
    print("\n## Custom ELF sizes\n")
    for name in NAMES[:4]:
        print(f"- {name} {reports[name]['elf_bytes']} bytes, SHA-256 `{reports[name]['elf_sha256']}`")
    print("\nFull includes reveal, draw and administration. The other three implement only the purchase path.")
    print("Candy Machine and Guard are shared deployments and have no comparable custom ELF size.")
    print("Candy uses exact sequential Rootbits URIs. Hidden is an extra control with decimal suffixes.")
    print("\n## Rejections\n")
    print("CU through the failed transaction, including any successful first half. Parentheses show NFTs retained.\n")
    print("| NFTs | implementation | short by 1 raw unit | wallet limit | paused | supply |")
    print("|---:|---|---:|---:|---:|---:|")
    for n in SIZES:
        for name in NAMES:
            split = (n, "buy", 0, True) in rows[name]
            details = []
            for case in ("short", "limit", "paused", "supply"):
                row = rows[name][n, case, 0, split]
                details.append(f"{costs(row['parts'], 'cu')} ({row['completed']})")
            print(f"| {n} | {name}{' 4+4' if split else ''} | " + " | ".join(details) + " |")


if __name__ == "__main__":
    main(sys.argv[1])
