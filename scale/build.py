from pathlib import Path
import subprocess as sp, sys, shutil

src = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
out.mkdir(exist_ok=True, parents=True)
tool = "1.89.0-sbpf-solana-v1.52"
target = "sbpf-solana-solana"
obj = Path.home() / ".cache/solana/v1.52/platform-tools/llvm/bin/llvm-objcopy"
for impl in ("rootbit", "rust", "anchor"):
    for suite in ("suite", "defi", "integrated"):
        integrated = suite == "integrated"
        jobs = (
            [src / suite / (k + ".root") for k in ["swap", "stake", "repay", "fill"]]
            if integrated
            else sorted((src / suite / "src").glob("*/program.root"))
        )
        for mode, p in enumerate(jobs, 1):
            name = p.stem if integrated else p.parent.name
            dst = out / f"{name}-{impl}.so"
            print(dst.name, flush=True)
            if impl == "rootbit":
                sp.run([sys.executable, "rootbit.py", p, "-o", dst], check=True)
                continue
            work = out / impl
            (work / "src").mkdir(exist_ok=True, parents=True)
            deps = 'anchor-lang="=1.2.2"' if impl == "anchor" else 'solana-define-syscall="=5.4.0"'
            (work / "Cargo.toml").write_text(f"""[package]
name="scale_{impl}"
version="0.1.0"
edition="2021"
[lib]
crate-type=["cdylib"]
[dependencies]
{deps}
[profile.release]
overflow-checks=true
lto="fat"
codegen-units=1
opt-level=3
""")
            shutil.copyfile(
                src / suite / ("" if integrated else "src/templates") / (impl + ".rs"),
                work / "src/lib.rs",
            )
            if integrated:
                (work / "src/common.rs").write_text(
                    f"const MODE:u8={mode};\n" + (p.parent / "common.rs").read_text()
                )
            else:
                shutil.copyfile(p.parent / "math.rs", work / "src/math.rs")
            shutil.copyfile(Path(__file__).with_name(impl + ".lock"), work / "Cargo.lock")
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
                    dst,
                ],
                check=True,
            )
