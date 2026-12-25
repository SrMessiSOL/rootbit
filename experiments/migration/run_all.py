"""Build the experimental compiler and replay the pinned fixtures locally."""
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
manifest = HERE.parent / "compiler" / "Cargo.toml"
fixtures = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(["cargo", "build", "--locked", "--offline", "--manifest-path",
                    manifest, "--target-dir", tmp], check=True)
    exe = Path(tmp) / "debug" / ("rootbit-next.exe" if sys.platform == "win32" else "rootbit-next")
    for script, args in [
        ("check.py", []),
        ("replay.py", [exe, fixtures / "puppet.so"]),
        ("priority.py", [exe, fixtures / "puppet.so"]),
        ("composition.py", [exe, fixtures]),
    ]:
        subprocess.run([sys.executable, "-B", HERE / script, *args], check=True)
