"""Discover on-chain program targets in the pinned Solana Foundation examples."""
from collections import Counter
from pathlib import Path, PurePosixPath
import subprocess
import tomllib


COMMIT = "dbda10716155e8a00ca2023d8660c32035bf17c4"
TREE = "6b8dd27fa1d6cc2686453a9e6aeed6598cde1444"
COUNTS = {"anchor": 36, "native": 17, "pinocchio": 33, "asm": 4}


def _tracked(root):
    def git(*args):
        return subprocess.check_output(
            ["git", "--no-optional-locks", "-C", str(root), *args]).decode("utf-8")

    top, head, tree = git("rev-parse", "--show-toplevel", "HEAD", "HEAD^{tree}").splitlines()
    if Path(top).resolve() != root or (head, tree) != (COMMIT, TREE):
        raise ValueError("expected the pinned program-examples checkout and tree")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("tracked program-examples files differ from the pin")
    # Refuse sparse or assume-unchanged files that status could have skipped.
    entries = git("ls-files", "-v", "-z").split("\0")
    if entries.pop() or any(not row.startswith("H ") for row in entries):
        raise ValueError("expected a complete tracked program-examples checkout")
    return {PurePosixPath(row[2:]) for row in entries}


def _discover(root, files):
    assembly = {p for p in files if p.suffix == ".s"}
    rows = []
    for manifest in sorted(p for p in files if p.name == "Cargo.toml"):
        folder = manifest.parent
        data = tomllib.loads((root / manifest).read_text(encoding="utf-8"))
        target = data.get("lib", {})
        if folder.name == "asm":
            matches = [p for p in assembly if folder in p.parents]
            if len(matches) != 1:
                raise ValueError(f"expected one assembly entry in {folder}")
            source = matches[0]
            assembly.remove(source)
        elif "cdylib" in target.get("crate-type", ()):
            source = folder / target.get("path", "src/lib.rs")
            if source not in files:
                raise ValueError(f"missing tracked entry {source}")
        else:
            continue
        framework, = (part for part in folder.parts if part in COUNTS)
        topic = "/".join(folder.parts[:folder.parts.index(framework)])
        package = data["package"]["name"]
        lib = source.stem if framework == "asm" else target.get("name", package.replace("-", "_"))
        rows.append(dict(path=folder.as_posix(), framework=framework, topic=topic,
                         package=package, lib=lib, source=source.as_posix()))
    if assembly:
        raise ValueError(f"unclaimed assembly entries {sorted(assembly)}")
    return sorted(rows, key=lambda row: row["path"])


def catalog(root: Path) -> list[dict]:
    root = root.resolve()
    rows = _discover(root, _tracked(root))
    if Counter(r["framework"] for r in rows) != COUNTS or len({r["path"] for r in rows}) != len(rows):
        raise ValueError("incomplete or duplicate program-examples inventory")
    return rows
