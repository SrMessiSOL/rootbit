"""Show which CLI the current shell reached without compiling a program."""
import argparse
from importlib.metadata import PackageNotFoundError, distribution
import json
from pathlib import Path
import platform
import re
import sys

from . import __version__
from .build_profile import NAME


def details():
    revision = None
    try:
        package = distribution("rootbit-solana")
        # A source checkout can shadow another installation in site-packages.
        if Path(package.locate_file("rb/doctor.py")).resolve() == Path(__file__).resolve():
            match = re.search(r"\+preview\.g([0-9a-f]{40})$", package.version)
            if match:
                revision = match[1]
    except PackageNotFoundError:
        pass
    try:
        import z3
        solver = z3.get_version_string()
    except (ImportError, OSError):
        solver = None
    return dict(compiler=__version__, preview_commit=revision, python=platform.python_version(),
                interpreter=sys.executable, module=str(Path(__file__).resolve().parent),
                profile=NAME, solver=solver)


def run(argv):
    parser = argparse.ArgumentParser(prog="rootbit doctor", description=__doc__)
    parser.add_argument("--json", action="store_true", help="print environment details as JSON")
    args = parser.parse_args(argv)
    info = details()
    if args.json:
        print(json.dumps(info, indent=2))
        return
    print(f"Rootbit {info['compiler']}")
    if info["preview_commit"]:
        print("Developer Preview " + info["preview_commit"])
    print(f"Python {info['python']} ({info['interpreter']})")
    print("Compiler directory " + info["module"])
    print(f"Shared build option --profile {info['profile']}")
    if info["solver"]:
        print("Z3 " + info["solver"])
    else:
        print("Z3 unavailable. To certify the preview counter, install requirements.txt from the preview folder.")
    print("Start with rootbit template counter demo")
