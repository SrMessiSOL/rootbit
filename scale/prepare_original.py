from pathlib import Path
import sys, shutil

src = Path(sys.argv[1])
out = Path(sys.argv[2])
out.mkdir(exist_ok=True)
for name in ("libraries/math", "token-swap/program"):
    a = src / name
    b = out / name
    shutil.copytree(a / "src", b / "src", dirs_exist_ok=True)
    s = (a / "Cargo.toml").read_text().split("[dev-dependencies]")[0]
    if name.startswith("token"):
        s += '\n[lib]\ncrate-type=["cdylib"]\n'
    (b / "Cargo.toml").write_text(s)
(out / "Cargo.toml").write_text(
    '[workspace]\nresolver="2"\nmembers=["libraries/math","token-swap/program"]\n[profile.release]\nlto="fat"\ncodegen-units=1\noverflow-checks=true\n'
)
shutil.copyfile(
    Path(__file__).with_name("ports") / "locks" / "spl-original.lock", out / "Cargo.lock"
)
