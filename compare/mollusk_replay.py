"""Run from the repository root after building compare/mollusk."""
import argparse
import csv
import os
from pathlib import Path
import subprocess
import tempfile

from signed_replay import artifacts, replay


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--external", type=Path)
    args = parser.parse_args()
    binary = Path("compare/mollusk/target/debug/rootbit-mollusk" + (".exe" if os.name == "nt" else ""))
    if not binary.is_file():
        binary = Path(os.environ["CARGO_TARGET_DIR"]) / "debug" / binary.name if "CARGO_TARGET_DIR" in os.environ else binary
    groups = {}
    with open("suite/vectors.csv", newline="") as f:
        for group, _, *numbers in csv.reader(f):
            groups.setdefault(group, []).append(tuple(map(int, numbers)))
    count = 0
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "kernel.so"
        for group, rows in groups.items():
            for name, wide, elf in artifacts(group, args.external):
                code = replay(elf, wide, rows)
                if not code:
                    raise ValueError("missing rejection code")
                records = [(int(wide), op, x, y, z, v, out, 0)
                           for op, _, x, y, z, v, out in rows]
                records.append((int(wide), 4, 1, 1, 1, 1, 1, code))
                path.write_bytes(elf)
                payload = "".join(" ".join(map(str, rec)) + "\n" for rec in records)
                subprocess.run([binary, path], input=payload, text=True, check=True)
                print(group, name, len(records), code)
                count += len(records)
    expected = 1392 if args.external else 928
    if count != expected:
        raise ValueError((count, expected))
    print(count, "paired checks passed")
    if not args.external:
        print("Rootbit only. Lean and Rattle require --external.")


if __name__ == "__main__":
    main()
