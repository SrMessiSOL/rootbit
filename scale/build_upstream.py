from pathlib import Path
import shutil, sys, subprocess as sp, re

p = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
for lang in ["anchor", "pinocchio"]:
    for item in ("timelock", "rate-limit"):
        src = p / "security" / item / lang / ("programs/" + item if lang == "anchor" else "program")
        work = out / (item + "-" + lang)
        shutil.copytree(src / "src", work / "src", dirs_exist_ok=True)
        manifest = (src / "Cargo.toml").read_text().split("[dev-dependencies]")[0]
        deps = (p / "Cargo.toml").read_text()
        manifest = re.sub(
            r"(?m)^([\w-]+)\.workspace = true$",
            lambda m: re.search(r"(?m)^" + m[1] + r" = .+$", deps)[0],
            manifest,
        )
        manifest += '\n[workspace]\n[profile.release]\noverflow-checks=true\nlto="fat"\ncodegen-units=1\nopt-level=3\n'
        if lang == "pinocchio" and (out / "vendor").is_dir():
            manifest += "\n[patch.crates-io]\n"
            for path in sorted((out / "vendor").glob("*/Cargo.toml")):
                manifest += (
                    path.parent.name.rsplit("-", 1)[0]
                    + '={path="'
                    + path.parent.as_posix()
                    + '"}\n'
                )
        (work / "Cargo.toml").write_text(manifest)
        lib = item.replace("-", "_") + ("_pinocchio_program" if lang == "pinocchio" else "")
        target = "sbpf-solana-solana"
        obj = Path.home() / ".cache/solana/v1.52/platform-tools/llvm/bin/llvm-objcopy"
        print(lang, item, flush=True)
        shutil.copyfile(
            Path(__file__).parent / "ports/locks" / (work.name + ".lock"), work / "Cargo.lock"
        )
        sp.run(
            [
                "cargo",
                "+1.89.0-sbpf-solana-v1.52",
                "build",
                "--release",
                "--offline",
                "--locked",
                "--target",
                target,
                "--target-dir",
                out / "anchor/target",
            ],
            cwd=work,
            check=True,
        )
        sp.run(
            [
                obj,
                "--strip-all",
                out / "anchor/target" / target / "release" / f"{lib}.so",
                out / f"{item}-{lang}-original.so",
            ],
            check=True,
        )
