from pathlib import Path
import subprocess, sys

for stage in ("entry", "checks", "math"):
    subprocess.run(
        [sys.executable, Path(__file__).with_name("build_live.py"), sys.argv[1], stage], check=True
    )
