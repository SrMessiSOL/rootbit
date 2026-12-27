"""Use an unmodified SPL source tree and the existing pinned v4 lock."""

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent


def prepare(src, out):
    target = out / "upstream"
    manifest_path = src / "Cargo.toml"
    if (
        hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        != "53acf1699683b3e5230958b4c452f8f26f5c34a2e9aac3f48cc4e95b8b012e58"
    ):
        raise RuntimeError("Unexpected SPL manifest")
    manifest = manifest_path.read_text(encoding="utf-8")
    assert 'name = "spl-token-lending"' in manifest
    assert 'version = "0.2.0"' in manifest
    source_files = sorted(p.relative_to(src) for p in (src / "src").rglob("*") if p.is_file())
    copied = target / "src"
    if copied.exists():
        current = sorted(p.relative_to(target) for p in copied.rglob("*") if p.is_file())
        if current != source_files or any(
            (target / p).read_bytes() != (src / p).read_bytes() for p in current
        ):
            raise RuntimeError("Supply a fresh output directory for changed sources")
    else:
        shutil.copytree(src / "src", copied)
    source_id = hashlib.sha256()
    for path in source_files:
        source_id.update(path.as_posix().encode() + b"\0" + (src / path).read_bytes())
    print("Upstream source SHA256", source_id.hexdigest())
    if source_id.hexdigest() != "00744d8d45c7ef69d9d1fddba0ddc30a0d1ca40006bf8e171f5d06e1bf5a610b":
        raise RuntimeError("Upstream source mismatch. Use the pinned checkout with LF line endings")
    release = manifest.partition("[dev-dependencies]")[0]
    release += '\n[lib]\ncrate-type = ["cdylib", "lib"]\n[workspace]\n'
    (target / "Cargo.toml").write_bytes(release.encode())
    shutil.copyfile(HERE.parent / "ports/locks/lending.lock", target / "Cargo.lock")
    return target


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("src", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--prepare-only", action="store_true")
    args = cli.parse_args()
    target = prepare(args.src.resolve(), args.out.resolve())
    if not args.prepare_only:
        import os

        env = dict(os.environ, CARGO_TARGET_DIR=str(target.parent / "target"))
        subprocess.run(
            [
                "cargo",
                "build-sbf",
                "--no-rustup-override",
                "--skip-tools-install",
                "--manifest-path",
                str(target / "Cargo.toml"),
                "--sbf-out-dir",
                str(target.parent),
                "--",
                "--locked",
                "--offline",
            ],
            env=env,
            check=True,
        )
