"""Validate the archived hashes after re-running the experiment."""
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
E = ROOT / "evidence"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check(actual, expected, label):
    if expected != actual:
        raise SystemExit(f"Unexpected {label}: {actual!r} != {expected!r}")


def main():
    archive = read(ROOT / "expected.json")
    for name, digest in archive["source"].items():
        check(hashlib.sha256((ROOT / "sources" / name).read_bytes()).hexdigest(), digest, name)
    report = read(E / "matrix.json")
    mode = "combined" if report["profiles"]["scalar_cleanup"] else "proof-only"
    ref = archive[mode]
    check(report["profiles"], ref["options"], "matrix options")
    check(report["summary"], ref["summary"], "matrix totals")
    check(read(E / "rootbit_profile.json"), ref["options"], "compiler options")
    for candidate, expected in zip(report["workloads"], ref["matrix"], strict=True):
        for key, value in expected.items():
            check(candidate[key], value, f"{candidate['name']} {key}")
    results = read(E / "comparison.json")
    linked = read(E / "linked_check.json")
    check(linked["queries_rechecked"], 62, "solver checks")
    for name, peers in ref["programs"].items():
        for profile, expected in peers.items():
            path = E / f"{name}-{profile}.so"
            check(hashlib.sha256(path.read_bytes()).hexdigest(), expected, path.name)
            check(linked[name]["profiles"][profile]["elf_sha256"], expected, "linked ELF")
            row = results[name][profile]
            check(row["elf_sha256"], expected, "replayed ELF")
            check(row["matches"], {"refund": 1248, "move": 1684}[name], "matches")
            check(row["cases"], row["matches"], "receipt count")
    print(mode, "source, options, matrix, VM and linked ELF hashes match")


if __name__ == "__main__":
    main()
