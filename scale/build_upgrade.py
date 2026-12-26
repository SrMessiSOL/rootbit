from pathlib import Path
import shutil, sys, subprocess as sp

src, out = map(lambda v: Path(v).resolve(), sys.argv[1:3])
name = src.parent.name
if name not in {"token-upgrade", "stateless-asks"}:
    raise ValueError(name)
work = out / name
stem = "upgrade" if name == "token-upgrade" else "asks"
lib = "spl_token_upgrade.so" if stem == "upgrade" else "stateless_asks.so"
shutil.copytree(src / "src", work / "src", dirs_exist_ok=True)
(work / "Cargo.toml").write_text(
    (src / "Cargo.toml").read_text().split("[dev-dependencies]")[0]
    + '\n[lib]\ncrate-type=["cdylib"]\n[workspace]\n[profile.release]\nlto="fat"\ncodegen-units=1\noverflow-checks=true\n'
)
if stem == "asks":
    import urllib.request, tarfile, hashlib, io

    path = out / "client.crate"
    name = "spl-associated-token-account-client"
    data = (
        path.read_bytes()
        if path.exists()
        else urllib.request.urlopen(
            f"https://static.crates.io/crates/{name}/{name}-2.0.0.crate", timeout=30
        ).read()
    )
    if (
        hashlib.sha256(data).hexdigest()
        != "d6f8349dbcbe575f354f9a533a21f272f3eb3808a49e2fdc1c34393b88ba76cb"
    ):
        raise ValueError("client digest mismatch")
    with tarfile.open(fileobj=io.BytesIO(data)) as f:
        f.extractall(work, filter="data")
    with (work / "Cargo.toml").open("a") as f:
        f.write(f'\n[patch.crates-io]\n{name}={{path="{name}-2.0.0"}}\n')
lock = Path(__file__).parent / "ports/locks" / (stem + ".lock")
shutil.copyfile(lock if lock.exists() else src.parents[1] / "Cargo.lock", work / "Cargo.lock")
target = "sbpf-solana-solana"
dest = out.parent / "spl-original/target"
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
        dest,
    ]
    + (["--locked"] if lock.exists() else []),
    cwd=work,
    check=True,
)
sp.run(
    [
        Path.home() / ".cache/solana/v1.52/platform-tools/llvm/bin/llvm-objcopy",
        "--strip-all",
        dest / target / "release" / lib,
        out / (stem + "-original.so"),
    ],
    check=True,
)
