from pathlib import Path
import csv, sys, subprocess as sp, shutil

src, base, out = map(Path, sys.argv[1:])
out.mkdir(exist_ok=True)
evidence = Path(__file__).parent / "evidence"
for suite in ("suite", "defi", "integrated"):
    files = (
        [src / suite / (k + ".root") for k in ["swap", "stake", "repay", "fill"]]
        if suite == "integrated"
        else sorted((src / suite / "src").glob("*/program.root"))
    )
    for p in files:
        name = p.stem if suite == "integrated" else p.parent.name
        dest = out / (name + "-rootbit.so")
        sp.run([sys.executable, "rootbit.py", p, "-o", dest], check=True)
        for lang in ("rust", "anchor"):
            f = name + "-" + lang + ".so"
            shutil.copyfile(base / f, out / f)
for script, report in [("measure", "results"), ("integrated", "integrated")]:
    sp.run([sys.executable, Path(__file__).with_name(script + ".py"), src, out], check=True)

    def read(folder):
        with (folder / (report + ".csv")).open() as f:
            return list(csv.DictReader(f))

    expected = read(evidence)
    actual = read(out)
    if actual != expected or not all(r["ok"] == "True" for r in actual):
        raise ValueError(report + " differs from baseline (includes hashes, status and CU)")
    print(report, len(actual), "identical rows")
