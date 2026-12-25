"""Build just the 16 external kernels on Linux from prepared trusted source trees."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, help="prepared W from compare/rebuild.sh")
    parser.add_argument("output", type=Path, help="new replay directory")
    args = parser.parse_args()
    w = args.workspace.resolve()
    out = args.output.resolve()
    root = Path(__file__).resolve().parents[1]
    backend = w / "lean-rattle"
    revision = subprocess.check_output(["git", "-C", backend, "rev-parse", "HEAD"], text=True).strip()
    if revision != "d9db05979dbe443e50ad96aaa45c0f5a1b36365a":
        raise ValueError("unexpected lean-rattle revision")
    compiler = w / "compiler"
    if hashlib.sha256(compiler.read_bytes()).hexdigest() != "f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0":
        raise ValueError("unexpected Rattle compiler")
    hashes = dict(line.split()[::-1] for line in (root / "compare/inputs.sha256").read_text().splitlines())
    groups = sorted(p.stem for p in (root / "compare/rattle").glob("*.rt"))
    if len(groups) != 8 or out.exists():
        raise ValueError("need eight kernels and a new destination")
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        app = Path(tmp) / "app"
        lean = w / "lean-source"
        shutil.copytree(lean / "LeanSVM", app / "LeanSVM")
        for path in [lean / "lean-toolchain", root / "bench/lean/lakefile.toml",
                     root / "suite/src/Kernels.lean", root / "suite/src/EmitK.lean"]:
            shutil.copy(path, app)
        run("lake", "build", "LeanSVM.Compiler.Driver", "LeanSVM.CPI", cwd=app)
        env = dict(os.environ, LEAN_PATH=f"{app}/.lake/build/lib/lean:{app}")
        run("lean", "-o", "Kernels.olean", "Kernels.lean", cwd=app, env=env)
        run("lean", "--run", "EmitK.lean", cwd=app, env=env)
        env = dict(os.environ, RATTLE_ROOT=str(w / "anthropic/rattle"), RATTLE_BIN=str(compiler))
        bundle = Path(tmp) / "bundle"
        for impl in ("lean", "rattle"):
            (bundle / "bin" / impl).mkdir(parents=True)
        for group in groups:
            shutil.copy(app / f"{group}.so", bundle / "bin/lean")
            run(backend / "rattle-sbf", "build", root / f"compare/rattle/{group}.rt",
                "--stateful", "-o", bundle / f"bin/rattle/{group}.so", env=env, cwd=root)
            for impl in ("lean", "rattle"):
                name = f"bin/{impl}/{group}.so"
                if hashlib.sha256((bundle / name).read_bytes()).hexdigest() != hashes[name]:
                    raise ValueError(f"hash mismatch: {name}")
        bundle.rename(out)


if __name__ == "__main__":
    main()
