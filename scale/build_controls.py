from pathlib import Path
import subprocess as sp, sys, shutil
from solders.pubkey import Pubkey

root = Path(__file__).parent
out = Path(sys.argv[1]).resolve()
for lang in ["rust", "anchor", "pin"]:
    work = out / ("exchange-" + lang)
    (work / "src").mkdir(parents=True, exist_ok=True)
    deps = """solana-account-info="=3.2.0"
solana-cpi="=3.1.0"
solana-instruction="=3.5.1"
solana-program-error="=3.0.1"
solana-program-entrypoint="=3.1.1"
solana-pubkey={version="=4.4.0",features=["curve25519"]}
"""
    if lang == "anchor":
        deps += 'anchor-lang="=1.2.2"\n'
    if lang == "pin":
        deps = """pinocchio={version="=0.12.0",features=["cpi","copy"]}
pinocchio-token="=0.8.0"
solana-address={version="=2.10.0",features=["curve25519","decode"]}
[patch.crates-io]
"""
        for path in sorted((out / "vendor").glob("*/Cargo.toml")):
            deps += (
                path.parent.name.rsplit("-", 1)[0] + '={path="' + path.parent.as_posix() + '"}\n'
            )
    (work / "Cargo.toml").write_text(
        """[package]
name="exchange"
version="0.1.0"
edition="2021"
[lib]
crate-type=["cdylib"]
[features]
pin=[]
anchor=[]
rust=[]
[profile.release]
lto="fat"
codegen-units=1
overflow-checks=true
[dependencies]
"""
        + deps
    )
    consts = "".join(
        f"const {name}:[u8;32]={list(bytes(Pubkey.from_string(val)))};\n"
        for name, val in [
            ("OLD", "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"),
            ("NEW", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"),
        ]
    )
    (work / "src/lib.rs").write_text(consts + (root / "ports/exchange.rs").read_text())
    target = "sbpf-solana-solana"
    lock = root / "ports/locks" / ("exchange-" + lang + ".lock")
    if lock.exists():
        shutil.copyfile(lock, work / "Cargo.lock")
    sp.run(
        [
            "cargo",
            "+1.89.0-sbpf-solana-v1.52",
            "build",
            "--offline",
            "--features",
            lang,
            "--release",
            "--target",
            target,
            "--target-dir",
            out / "anchor/target",
        ]
        + (["--locked"] if lock.exists() else []),
        cwd=work,
        check=True,
    )
    sp.run(
        [
            Path.home() / ".cache/solana/v1.52/platform-tools/llvm/bin/llvm-objcopy",
            "--strip-all",
            out / "anchor/target" / target / "release/exchange.so",
            out / f"exchange-{lang}.so",
        ],
        check=True,
    )
