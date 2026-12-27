"""Refresh generated files for the tracked working tree, or check without writing."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = Path("docs/compiler.zip")
MANIFEST = Path("SHA256SUMS")


def refresh(check):
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    # Compare directory components as strings. WindowsPath folds case by default.
    paths = sorted((Path(p.decode()) for p in tracked.split(b"\0") if p),
                   key=lambda path: path.parts)
    if BUNDLE not in paths or MANIFEST not in paths:
        raise SystemExit("Run from a complete Rootbit checkout.")
    with TemporaryDirectory() as tmp:
        built = Path(tmp) / "compiler.zip"
        subprocess.run([sys.executable, "tools/playground.py", "--output", built],
                       check=True, cwd=ROOT)
        entries = []
        for path in paths:
            if path == MANIFEST:
                continue
            source = built if path == BUNDLE else ROOT / path
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            entries.append(f"{digest}  {path.as_posix()}\n")
        stale = []
        for path, data in [(BUNDLE, built.read_bytes()), (MANIFEST, "".join(entries).encode())]:
            dest = ROOT / path
            if not dest.exists() or dest.read_bytes() != data:
                stale.append(str(path))
                if not check:
                    dest.write_bytes(data)
        if stale and check:
            raise SystemExit("Stale " + ", ".join(stale) + ". Run python3 tools/refresh.py")
        print("Updated " + ", ".join(stale) if stale else "Generated files match.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail on drift without writing")
    refresh(parser.parse_args().check)
