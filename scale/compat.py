from measure import *
import subprocess as sp

exe = sys.argv[3]
success = {}
for suite in ("suite", "defi", "integrated"):
    files = (
        [src / suite / (k + ".root") for k in ["swap", "stake", "repay", "fill"]]
        if suite == "integrated"
        else sorted((src / suite / "src").glob("*/program.root"))
    )
    for path in files:
        name = path.stem if suite == "integrated" else path.parent.name
        dest = out / (name + "-next.so")
        res = sp.run([exe, "build", path, dest], capture_output=True, text=True)
        if not res.returncode:
            success[name] = dest.read_bytes()
        print(
            name,
            res.returncode,
            res.stderr.strip()[:100] if res.returncode else dest.stat().st_size,
        )
with (out / "compat.csv").open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow("name op i negative status ok".split())
    for _, name, op, i, neg, case, expected in vectors():
        if name not in success:
            continue
        r = replay(case, success[name])[0]
        ok = (r["status"] is not None) == neg and r["accounts"]["cell"]["data"] == expected
        w.writerow([name, op, i, neg, r["status"], ok])
