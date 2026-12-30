"""Recompile the external SolanaBench corpus in a fresh interpreter per compiler."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

corpus, revision, compiler_path, commit, lane, output = sys.argv[1:]
sys.path.insert(0, compiler_path)
from rb import compiler, ir

base = Path(corpus)
out = Path(output)
manifest = (base / "results/v0.1.0/anza-10000/build.json").read_bytes()
digest = sha256(manifest).hexdigest()
if digest != "d51007b7f3ab376148552342f846ce86652b6e7b2e9c79c57b5a7b841c4bd9b5":
    raise ValueError("Unexpected SolanaBench manifest")
ops = json.loads(manifest)["ops"]
if len(ops) != 48 or len({row["name"] for row in ops}) != 48:
    raise ValueError("Expected 48 distinct workloads")

rows = []
for op in ops:
    name = op["name"]
    if not re.fullmatch("[a-z0-9_]+", name):
        raise ValueError(name)
    ref = op["builds"]["root"]
    src = (base / "benchmarks/solana/out" / name / "calc.root").read_bytes()
    if sha256(src).hexdigest() != ref["source"]:
        raise ValueError(f"Source mismatch in {name}")
    elf = compiler.compile_program(ir.encode(src.decode("utf-8")))[0]
    if not elf.startswith(b"\x7fELF"):
        raise ValueError(f"Invalid ELF in {name}")
    h = sha256(elf).hexdigest()
    rows.append(dict(name=name, source=ref["source"], expected_sha256=ref["sha256"],
                     expected_bytes=ref["bytes"], sha256=h, bytes=len(elf),
                     match=h == ref["sha256"] and len(elf) == ref["bytes"]))
    if lane == "candidate":
        (out / "elf").mkdir(exist_ok=True)
        (out / "elf" / f"{name}.so").write_bytes(elf)

matches = sum(r["match"] for r in rows)
report = dict(corpus=revision, manifest_sha256=digest, compiler_commit=commit,
              lane=lane, matches=matches, total=len(rows), workloads=rows)
(out / f"mycelium-{lane}.json").write_text(json.dumps(report, indent=2) + "\n")
print(f"Mycelium {lane}: {matches}/48 ELF matches, 48/48 source hashes verified")
if lane != "candidate" and matches != len(rows):
    raise SystemExit(f"{lane} failed to reproduce Mycelium's artifacts")
