"""Build the same preview wheel twice in fresh trees and stamp its Git revision."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def build(revision, epoch):
    with TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        src.mkdir()
        shutil.copytree(ROOT / "rb", src / "rb", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for path in ["rootbit.py", "pyproject.toml", "README.md", "LICENSE"]:
            shutil.copyfile(ROOT / path, src / path)
        config = (ROOT / "setup.cfg").read_text(encoding="utf-8")
        version = re.search(r'^__version__ = "([^"]+)"$', (src / "rb/__init__.py").read_text(), re.M)[1]
        # Only the wheel metadata gets a local version. Source, compiler flags
        # and the reported language version stay identical to the checkout.
        field = "version = attr: rb.__version__"
        if config.count(field) != 1 or "+" in version:
            raise ValueError("unexpected release metadata")
        (src / "setup.cfg").write_text(
            config.replace(field, f"version = {version}+preview.g{revision}"), encoding="utf-8")
        subprocess.run([sys.executable, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
                        "wheel", "--no-index", "--no-cache-dir", "--no-deps", "--no-build-isolation",
                        "--wheel-dir", tmp, "."],
                       cwd=src, env=dict(os.environ, SOURCE_DATE_EPOCH=epoch, PYTHONHASHSEED="0"), check=True)
        wheel, = Path(tmp).glob("rootbit_solana-*.whl")
        if f"+preview.g{revision}-py3-none-any.whl" not in wheel.name:
            raise ValueError("unexpected wheel tag")
        with ZipFile(wheel) as archive:
            for path in ["rootbit.py", *(p.relative_to(ROOT).as_posix() for p in (ROOT / "rb").rglob("*.py")),
                         "rb/templates/counter.root", "rb/templates/transfer.root"]:
                if archive.read(path) != (ROOT / path).read_bytes():
                    raise ValueError(f"wheel source differs from checkout in {path}")
        return wheel.name, wheel.read_bytes()


def main(out):
    revision = git("rev-parse", "HEAD")
    if revision != os.environ["GITHUB_SHA"] or git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError("expected a clean checkout at the workflow revision")
    epoch = git("log", "-1", "--format=%ct")
    name, payload = build(revision, epoch)
    if (name, payload) != build(revision, epoch):
        raise ValueError("wheel bytes differ between clean builds")
    out.mkdir(parents=True, exist_ok=False)
    (out / name).write_bytes(payload)
    digest = sha256(payload).hexdigest()
    wheel = f"./{name} --hash=sha256:{digest}\n"
    solver = (ROOT / "tools/preview/solver.lock").read_text(encoding="utf-8")
    (out / "offline.txt").write_text(wheel, encoding="utf-8")
    (out / "requirements.txt").write_text(wheel + solver, encoding="utf-8")
    shutil.copyfile(ROOT / "PREVIEW.md", out / "START-HERE.md")
    shutil.copyfile(ROOT / "LICENSE", out / "LICENSE")
    manifest = dict(revision=revision, profile="experimental", wheel=name, wheel_sha256=digest,
                    repository="SrMessiSOL/rootbit", workflow_run=os.environ["GITHUB_RUN_ID"])
    (out / "preview.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    sums = "".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(out.iterdir()))
    (out / "SHA256SUMS").write_text(sums, encoding="utf-8")
    print(f"Two identical wheel builds. SHA256 {digest}")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(f"Preview commit {revision}\n\nWheel SHA256 `{digest}`", file=summary)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
