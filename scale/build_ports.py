"""Build isolated state adapters with the existing locked scale toolchain."""

import subprocess as sp, shutil, sys
from pathlib import Path

root = Path(__file__).resolve().parent
out = Path(sys.argv[1]).resolve()
tool = "1.89.0-sbpf-solana-v1.52"
target = "sbpf-solana-solana"
obj = Path.home() / ".cache/solana/v1.52/platform-tools/llvm/bin/llvm-objcopy"
for impl, dep in [("rust", 'solana-define-syscall="=5.4.0"'), ("anchor", 'anchor-lang="=1.2.2"')]:
    work = out / impl
    (work / "src").mkdir(parents=True, exist_ok=True)
    (work / "Cargo.toml").write_text(f"""[package]
name="scale_{impl}"
version="0.1.0"
edition="2021"
[lib]
crate-type=["cdylib"]
[dependencies]
{dep}
[profile.release]
overflow-checks=true
lto="fat"
codegen-units=1
opt-level=3
""")
    shutil.copyfile(root / (impl + ".lock"), work / "Cargo.lock")
    shutil.copyfile(root / "ports" / (impl + ".rs"), work / "src/lib.rs")
    for name in sys.argv[2:] or ["timelock", "rate_limit"]:
        if name not in {"timelock", "rate_limit", "swap"}:
            raise ValueError(name)
        shutil.copyfile(root / "ports" / (name + ".rs"), work / "src/common.rs")
        if name == "swap":
            from spl_source import upstream

            target_src = work / "src/common.rs"
            target_src.write_text(upstream(out.parent) + target_src.read_text())
        sp.run(
            [
                "cargo",
                "+" + tool,
                "build",
                "--locked",
                "--offline",
                "--release",
                "--target",
                target,
            ],
            cwd=work,
            check=True,
        )
        sp.run(
            [
                obj,
                "--strip-all",
                work / "target" / target / "release" / f"scale_{impl}.so",
                out / f"{name}-{impl}.so",
            ],
            check=True,
        )
