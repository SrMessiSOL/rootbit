"""Build offline, install into a clean environment and compare the three CLI entry points."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import venv


ROOT = Path(__file__).resolve().parents[1]


def check(wheels, work):
    env = dict(os.environ)
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
        env.pop(name, None)
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", PIP_DISABLE_PIP_VERSION_CHECK="1")

    def execute(*cmd, cwd=work, succeeds=True):
        result = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
        if result.returncode != (0 if succeeds else 1):
            raise ValueError((cmd, result.returncode, result.stdout[-1000:], result.stderr[-1500:]))
        return result.stdout

    # Build in a temporary tree with just the files that may ship. The
    # installed commands run in a separate directory without tools/ or rb/.
    src = work / "project"
    src.mkdir()
    for p in ("rb", "editor"):
        shutil.copytree(ROOT / p, src / p, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    for f in ("LICENSE", "README.md", "setup.cfg", "pyproject.toml", "rootbit.py"):
        shutil.copyfile(ROOT / f, src / f)
    execute(sys.executable, "-I", ROOT / "tools/package.py", cwd=src)
    zipapp = src / "dist/rootbit"
    pip = [sys.executable, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    offline = ["--no-index", "--no-cache-dir", "--find-links", wheels, "--no-deps"]
    execute(*pip, "wheel", *offline, "--wheel-dir", work, src)
    wheel, = work.glob("rootbit_solana-*.whl")
    target = work / "installed"
    venv.EnvBuilder(with_pip=False).create(target)
    binary = target / ("Scripts" if os.name == "nt" else "bin")
    python = binary / ("python.exe" if os.name == "nt" else "python")
    cli = binary / ("rootbit.exe" if os.name == "nt" else "rootbit")
    install = [*pip, "--python", python, "install", *offline]
    execute(*install, wheel)
    inputs = work / "inputs"
    shutil.copytree(ROOT / "scale/effects", inputs)
    for name in ("decision.promise", "decision.root"):
        shutil.copyfile(ROOT / "scale/promises" / name, inputs / name)
    for name in ("composed.json", "composed.root", "lending.root", "governance.root", "governance_finalize.root"):
        shutil.copyfile(ROOT / "scale/matrix" / name, inputs / name)
    commands = [[sys.executable, "-B", ROOT / "rootbit.py"], [python, "-I", zipapp], [cli]]
    if len({execute(*cmd, "--version") for cmd in commands}) != 1:
        raise ValueError("packaged versions differ")
    # No solver should be needed to compile a program. Proof requests
    # must fail explicitly before creating a file when Z3 is missing.
    execute(cli, inputs / "mileage.root", "-o", "standalone.so")
    refused = json.loads(execute(cli, "effects", inputs / "example.json", "-o", "missing.so", succeeds=False))
    if refused["status"] != "inconclusive" or "z3" not in refused["reason"] or (work / "missing.so").exists():
        raise ValueError("missing solver result")
    contract = inputs / "decision.promise"
    refused = json.loads(execute(cli, "certify", contract, "-o", "missing.so", succeeds=False))
    if refused["status"] != "inconclusive" or "z3" not in refused["reason"] or (work / "missing.so").exists():
        raise ValueError("missing solver at certification")
    lock = (ROOT / "tools/security/distribution.lock").read_text(encoding="utf-8")
    solver, = [line for line in lock.splitlines() if line.startswith("z3-solver==")]
    solver_lock = work / "solver.lock"
    solver_lock.write_text(solver+"\n", encoding="utf-8")
    execute(*install, "--require-hashes", "-r", solver_lock)
    proof = None
    for i, cmd in enumerate(commands):
        out = work / f"decision-{i}.so"
        report = json.loads(execute(*cmd, "certify", contract, "-o", out))
        if (report["status"] != "proved" or report["elf_sha256"] != sha256(out.read_bytes()).hexdigest()
                or json.loads(execute(*cmd, "certify", contract, "--against", out)) != report
                or (proof is not None and proof != report)):
            raise ValueError("different decision proof")
        proof = report
    print(contract.name, proof["elf_sha256"], "source = zipapp = installed CLI")
    for recipe in sorted(inputs.glob("*.json")):
        results = []
        for i, cmd in enumerate(commands):
            out = work / f"{recipe.stem}-{i}.so"
            data = json.loads(execute(*cmd, "effects", recipe, "-o", out))
            image = out.read_bytes()
            if data["status"] != "checked" or data["elf_sha256"] != sha256(image).hexdigest():
                raise ValueError("unexpected build report")
            if json.loads(execute(*cmd, "effects", recipe, "--against", out)) != data:
                raise ValueError("read-only report drift")
            results.append((image, data))
            out.write_bytes(image[:-1] + bytes([image[-1] ^ 1]))
            error = execute(*cmd, "effects", recipe, "--against", out, succeeds=False)
            if json.loads(error)["status"] != "inconclusive":
                raise ValueError("changed image accepted")
        if any(pair != results[0] for pair in results):
            raise ValueError("source, zipapp and installed CLI disagree")
        print(recipe.name, len(image), data["elf_sha256"], "source = zipapp = installed CLI")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheels", type=Path, help="local wheel directory from tools/security/distribution.lock")
    with TemporaryDirectory() as tmp:
        check(parser.parse_args().wheels.resolve(), Path(tmp))
