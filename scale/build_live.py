import sys, subprocess as sp, shutil
from pathlib import Path
from spl_source import upstream
from solders.pubkey import Pubkey

root = Path(__file__).resolve().parent
out = Path(sys.argv[1]).resolve()
target = "sbpf-solana-solana"
stage = sys.argv[2] if len(sys.argv) > 2 else None
markers = {"entry": "// VALIDATE_ACCOUNTS", "checks": "let q = get(d, 0)", "math": "drop(p);"}
if stage and stage not in markers:
    raise ValueError(stage)
prefix = "probe-" + stage + "-" if stage else "live-"
for lang in ("rust", "anchor"):
    work = out / (prefix + lang)
    (work / "src").mkdir(parents=True, exist_ok=True)
    manifest = """[package]
name="live"
version="0.1.0"
edition="2021"
[lib]
crate-type=["cdylib"]
[dependencies]
solana-account-info="=3.2.0"
solana-cpi="=3.1.0"
solana-instruction="=3.5.1"
solana-program-error="=3.0.1"
solana-program-entrypoint="=3.1.1"
solana-pubkey={version="=4.4.0",features=["curve25519"]}
"""
    code = (root / "ports/live.rs").read_text()
    if stage:
        marker = markers[stage]
        if marker not in code:
            raise ValueError(marker)
        retain = "core::hint::black_box((paid,used));" if stage == "math" else ""
        code = code.replace(marker, retain + "return Ok(());" + marker, 1)
    if lang == "anchor":
        manifest += 'anchor-lang="=1.2.2"\n'
        if code.count("// VALIDATE_ACCOUNTS") != 2:
            raise ValueError("missing account checks")
        code = (
            code.replace("// VALIDATE_ACCOUNTS", "checked::validate(pid,accounts,d)?;")
            + (root / "ports/validate.rs").read_text()
        )
    (work / "Cargo.toml").write_text(
        manifest
        + '[profile.release]\noverflow-checks=true\ncodegen-units=1\nlto="fat"\nopt-level=3\n'
    )
    token = list(bytes(Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")))
    (work / "src/lib.rs").write_text(
        f"const TOKEN:[u8;32]={token};\n" + upstream(out.parent, True) + code
    )
    lock = root / "ports/locks" / ("live-" + lang + ".lock")
    if lock.exists():
        shutil.copyfile(lock, work / "Cargo.lock")
    sp.run(
        [
            "cargo",
            "+1.89.0-sbpf-solana-v1.52",
            "build",
            "--offline",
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
            out / "anchor/target" / target / "release/live.so",
            out / (prefix + lang + ".so"),
        ],
        check=True,
    )
