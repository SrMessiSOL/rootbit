"""Bind comparisons to one checkout and rebuild the historical Foundation inputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = "experiments/solana-examples"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode("utf8").strip()


def identity(expected):
    revision = git("rev-parse", "HEAD")
    if revision != expected:
        raise ValueError(f"expected {expected}, checked out {revision}")
    paths = ("rb", EXAMPLES, "tools/compiler_line.py")
    if git("status", "--porcelain=v1", "--untracked-files=all", "--", *paths):
        raise ValueError("local compiler or fixture changes must be identified separately")
    return dict(revision=revision, compiler_tree=git("rev-parse", "HEAD:rb"),
                experiment_tree=git("rev-parse", "HEAD:"+EXAMPLES))


def build(expected):
    provenance = identity(expected)
    sys.path.insert(0, str(ROOT))
    from rb import ir
    from rb.compiler import compile_program

    sources = git("ls-files", "-z", "--", EXAMPLES+"/*.root").rstrip("\0").split("\0")
    if len(sources) < 78:
        raise ValueError("missing inputs from the integrated examples")
    rows = []
    for name in sources:
        path = ROOT / name
        raw = path.read_bytes()
        def compile_source():
            return compile_program(ir.encode(raw.decode("utf8")))[0]
        image = compile_source()
        if not image.startswith(b"\x7fELF") or image != compile_source():
            raise ValueError(f"unstable compiler output for {name}")
        rows.append(dict(source=name, source_sha256=sha256(raw).hexdigest(),
                         elf_bytes=len(image), elf_sha256=sha256(image).hexdigest()))
    for name, module in list(sys.modules.items()):
        if name == "rb" or name.startswith("rb."):
            if not Path(module.__file__).resolve().is_relative_to(ROOT / "rb"):
                raise ValueError(f"compiler module from another checkout: {name}")
    if identity(expected) != provenance:
        raise ValueError("checkout changed during replay")
    return dict(**provenance, profile="ir.encode + compile_program defaults", sources=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect", required=True, help="full expected Git commit")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = build(args.expect)
    args.out.write_text(json.dumps(report, indent=2)+"\n", encoding="utf8")
    print(report["revision"], report["compiler_tree"], len(report["sources"]), "reproducible builds")
