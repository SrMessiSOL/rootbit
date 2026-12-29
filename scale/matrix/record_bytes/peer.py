"""Build the three locked Pinocchio controls in an isolated temporary directory."""
import os
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent / "rust"
TARGET = "sbpfv3-solana-solana"
FLAGS = "-Zremap-cwd-prefix="
PROFILES = ("3", "z", "limit2")


def source(capacity, version, profile):
    code = (HERE / "src/lib.rs").read_text(encoding="utf8")
    code = code.replace("const N: usize = 4096;", f"const N: usize = {capacity};")
    if version == 2:
        code = code.replace("delta == 17", "delta == 17 || delta == 18").replace("mark == 0", "mark <= 1")
    if profile == "limit2":
        code = code.replace("program_entrypoint!(apply);", "program_entrypoint!(apply, 2);")
    return code.encode()


def build(tools, folder):
    suffix = ".exe" if os.name == "nt" else ""
    rust = tools / "rust/bin"
    llvm = tools / "llvm/bin"
    rustc, cargo, strip = rust/("rustc"+suffix), rust/("cargo"+suffix), llvm/("llvm-objcopy"+suffix)
    versions = [subprocess.check_output([x, "--version"], text=True).splitlines()[0]
                for x in (rustc, cargo, strip)]
    if "96d65bc22" not in versions[0] or "bbbd3a760" not in versions[1]:
        raise ValueError("Expected platform-tools v1.59")
    env = dict(os.environ, RUSTC=str(rustc), RUSTFLAGS=FLAGS, CARGO_TARGET_DIR=str(folder/"build"),
               CARGO_NET_OFFLINE="true", PATH=os.pathsep.join([str(rust), str(llvm), os.environ["PATH"]]))
    env.pop("CARGO_ENCODED_RUSTFLAGS", None)
    (folder / "src").mkdir()
    for name in ("Cargo.toml", "Cargo.lock"):
        shutil.copyfile(HERE/name, folder/name)
    for n in (2, 4096):
        for version in (1, 2):
            for profile in PROFILES:
                (folder/"src/lib.rs").write_bytes(source(n, version, profile))
                env["CARGO_PROFILE_RELEASE_OPT_LEVEL"] = "z" if profile == "z" else "3"
                subprocess.run([cargo, "build", "--offline", "--locked", "--release", "--target", TARGET],
                               cwd=folder, env=env, check=True)
                subprocess.run([strip, "--strip-all", folder/"build"/TARGET/"release/records.so",
                                folder/f"rust-{n}-{version}-{profile}.so"], check=True)
    return versions
