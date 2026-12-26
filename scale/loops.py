from measure import *
import subprocess as sp, shutil

obj = Path.home() / ".cache/solana/v1.52/platform-tools/llvm/bin/llvm-objcopy"


def loops():
    for steps in [1, 4, 16, 32, 64, 65]:
        name = f"recurrence{steps}"
        root = out / (name + ".root")
        root.write_text(f"""program recurrence
input tag:u8 op:u64 x:u64 y:u64 z:u64
account cell mut owned kind:u64 value:u64
require cell.kind == 42
require tag == 1
require op == 0
require z > 0
for i in 0..{steps}
    cell.value = (cell.value * x + y) / z
done
accept
""")
        for impl in ["next"] if len(sys.argv) > 3 else ["rootbit", "rust", "anchor"]:
            dst = out / f"{name}-{impl}.so"
            if impl == "next":
                r = sp.run([sys.argv[3], "build", root, dst], capture_output=True, text=True)
                if r.returncode:
                    print(steps, r.stderr[-150:])
                    continue
            elif impl == "rootbit":
                r = sp.run(
                    [sys.executable, "rootbit.py", root, "-o", dst], capture_output=True, text=True
                )
                if r.returncode:
                    print(steps, r.stderr[-180:], flush=True)
                    if steps != 65:
                        raise ValueError(r.stderr)
                    continue
            else:
                work = out / impl
                shutil.copyfile(src / "suite/src/templates" / (impl + ".rs"), work / "src/lib.rs")
                (
                    work / "src/math.rs"
                ).write_text(f"""fn evaluate(op:u64,x:u64,y:u64,z:u64,mut v:u64)->Option<u64>{{
    if op!=0 || z==0 {{return None}}
    for _ in 0..{steps} {{v=v.checked_mul(x)?.checked_add(y)? / z;}}
    Some(v)
}}""")
                sp.run(
                    [
                        "cargo",
                        "+1.89.0-sbpf-solana-v1.52",
                        "build",
                        "--offline",
                        "--locked",
                        "--release",
                        "--target",
                        "sbpf-solana-solana",
                    ],
                    cwd=work,
                    check=True,
                )
                sp.run(
                    [
                        obj,
                        "--strip-all",
                        work / "target/sbpf-solana-solana/release" / f"scale_{impl}.so",
                        dst,
                    ],
                    check=True,
                )
            elf = dst.read_bytes()
            for x, y, z, v in [
                (101, 13, 100, 10000),
                (5, 7, 6, 542),
                (3, 1, 0, 0),
                (2, 1, 2, 2**63),
            ]:
                w = v
                for _ in range(steps):
                    if not z or w * x + y >= 2**64:
                        break
                    w = (w * x + y) // z
                else:
                    yield steps, impl, elf, x, y, z, v, w
                    continue
                yield steps, impl, elf, x, y, z, v, None


with (out / ("next.csv" if len(sys.argv) > 3 else "loops.csv")).open("w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow("steps impl bytes cu x negative status ok hash".split())
    for steps, impl, elf, x, y, z, v, w in loops():
        ix = dict(accounts=[["cell", "w"]], data="01" + data(0, x, y, z))
        case = dict(
            program=pid,
            keys=dict(user="@payer", cell="@state"),
            initial=dict(
                user=dict(lamports=10**9),
                cell=dict(owner="$program", lamports=10**8, data=data(42, v)),
            ),
            steps=[dict(label="recurrence", payer="user", ix=[ix])],
        )
        r = replay(case, elf)[0]
        ok = (r["status"] is None) == (w is not None) and r["accounts"]["cell"]["data"] == data(
            42, v if w is None else w
        )
        writer.writerow(
            [steps, impl, len(elf), r["cu"], x, w is None, r["status"], ok, digest(elf)]
        )
        f.flush()
