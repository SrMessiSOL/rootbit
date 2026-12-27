from pathlib import Path
import subprocess as sp, sys, shutil

src, base, out = map(Path, sys.argv[1:])
out.mkdir(exist_ok=True)
for f in sorted(base.glob("*.so")):
    name, impl = f.stem.split("-")
    if impl != "rootbit":
        shutil.copyfile(f, out / f.name)
        continue
    sources = [
        p
        for p in [
            src / "suite/src" / name / "program.root",
            src / "defi/src" / name / "program.root",
            src / "integrated" / (name + ".root"),
            base / (name + ".root"),
        ]
        if p.is_file()
    ]
    if len(sources) != 1:
        raise ValueError(name)
    sp.run(
        [sys.executable, "rootbit.py", "--no-specialize", sources[0], "-o", out / f.name],
        check=True,
    )
    if f.read_bytes() != (out / f.name).read_bytes():
        raise ValueError("CHANGED " + name)
