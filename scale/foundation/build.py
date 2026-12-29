"""Build each upstream library in isolation, preserving Cargo features and crate paths."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def build(row, source, dest, log):
    folder = source / row["path"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    log.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise ValueError(f"expected a fresh output path {dest}")
    with log.open("wb") as trace:
        def execute(args, **kwargs):
            subprocess.run(args, cwd=folder, stdout=trace, stderr=subprocess.STDOUT,
                           check=True, timeout=900, **kwargs)
        if row["framework"] == "asm":
            with tempfile.TemporaryDirectory() as deploy:
                execute(["sbpf", "build", "--deploy-dir", deploy])
                image, = Path(deploy).rglob("*.so")
                shutil.copyfile(image, dest)
            return
        tools = Path(os.environ["PLATFORM_TOOLS"]).resolve()
        target = os.environ["SBF_TARGET"]
        staging = Path(os.environ["CARGO_TARGET_DIR"]) / target / "release"
        binary = staging / (row["lib"] + ".so")
        # Several crates have the same lib name. Never accept an earlier output.
        binary.unlink(missing_ok=True)
        cmd = [tools / "rust/bin/cargo", "build", "--lib", "--release", "--target", target,
               "--manifest-path", folder / "Cargo.toml"]
        if not any((p / "Cargo.toml").is_file() and "[workspace]" in
                   (p / "Cargo.toml").read_text(encoding="utf8")
                   for p in folder.parents if source in p.parents):
            cmd.append("--locked")
        execute(cmd)
        execute([tools / "llvm/bin/llvm-objcopy", "--strip-all", binary, dest])
