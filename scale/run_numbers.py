"""Differential test of generated sBPF against Rust checked operations."""

import sys, csv, random, subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from measure import replay, pid, out, src
from rb.compiler import Compiler
from rb.language import Program
from rb import ir
from rb.profile import analyze

TYPES = [s + str(n) for s in "ui" for n in (8, 16, 32, 64, 128)]


def bounds(t):
    n = int(t[1:])
    edge = 1 << (n - int(t.startswith("i")))
    return (-edge if t.startswith("i") else 0), edge - 1


def raw(t, v):
    return v.to_bytes(int(t[1:]) // 8, "little", signed=t.startswith("i")).hex()


def build(source):
    c = Compiler(Program(ir.encode(source)))
    binary, _ = c.build()
    return binary, analyze(c)["max_instructions"]


def execute(elf, args, old, role="result"):
    ix = dict(accounts=[[role, "sw"]], data=args)
    keys = {"payer": "@payer", role: "@state"}
    initial = {
        "payer": dict(lamports=10**9),
        role: dict(owner="$program", lamports=10**8, data=old),
    }
    case = dict(
        program=pid, keys=keys, initial=initial, steps=[dict(label="test", payer="payer", ix=[ix])]
    )
    r = replay(case, elf)[0]
    account = r["accounts"][role]
    if (
        account["owner"] != pid
        or account["lamports"] != 10**8
        or r["accounts"]["payer"]["lamports"] != 10**9 - r["fee"]
    ):
        raise ValueError("unexpected account metadata")
    return r["status"], account["data"], r["cu"]


def source_for(t, op):
    kind = t
    if op in TYPES:
        expr = op + "(x)"
        kind = op
    elif op == "cmp":
        kind = "i8"
        expr = "0"
    elif op == "neg":
        expr = "-x"
    else:
        expr = "x " + dict(add="+", sub="-", mul="*", div="/", rem="%")[op] + " y"
    body = "result.value = " + expr
    if op == "cmp":
        body = """if x < y
result.value = -1
else
if x > y
result.value = 1
else
result.value = 0
end
end"""
    return (
        f"""program checked_math
checked integers
input x:{t} y:{t}
account result signer mut owned value:{kind}
{body}
accept
""",
        kind,
    )


def vectors(t, op, rng):
    lo, hi = bounds(t)
    v = {
        (0, 1),
        (1, 0),
        (0, 0),
        (hi, 1),
        (lo, 0),
        (lo, 1),
        (hi, hi),
        (lo, hi),
        (lo, lo),
        (hi, 2),
        (1, hi),
        (0, hi),
        (hi, 0),
        (1, 2),
    }
    if lo < 0:
        v.update(
            [
                (lo, -1),
                (lo, 2),
                (lo, -2),
                (hi, -1),
                (-1, -1),
                (-1, 0),
                (-7, 3),
                (7, -3),
                (-7, -3),
                (-1, 2),
                (1, -2),
                (-1, lo),
                (hi, lo),
            ]
        )
    if int(t[1:]) == 128:
        v.update(
            [
                (2**63, 2**63),
                (2**64 + 1, 2**61),
                (2**64 - 1, 1),
                (2**64, 2**63),
                (2**64, 2**64),
                (hi, 2**64 + 7),
                (hi, 2**64 - 1),
                (lo, 2**64 + 123),
            ]
        )
        if lo < 0:
            v.update([(-(2**64), 2**64), (-(2**64), 1), (-(2**64), -1), (lo, 2**64 - 1)])
    if op in TYPES:
        l, h = bounds(op)
        v = {(x, 0) for x in (lo, hi, -1, 0, 1, l - 1, l, l + 1, h - 1, h, h + 1) if lo <= x <= hi}
    for _ in range(8):
        v.add((rng.randint(lo, hi), rng.randint(lo, hi) if op not in TYPES else 0))
    return sorted(v)


def run():
    rng = random.Random(735)
    oracle = out / ("oracle.exe" if sys.platform == "win32" else "oracle")
    subprocess.run(
        ["rustc", "--edition", "2021", src / "experiments/contracts/oracle.rs", "-o", oracle],
        check=True,
    )
    for t in TYPES:
        for op in ["add", "sub", "mul", "div", "rem", "neg", "cmp"] + TYPES:
            source, k = source_for(t, op)
            binary, maximum = build(source)
            cases = vectors(t, op, rng)
            req = "".join(f"{t} {op} {x} {y}\n" for x, y in cases)
            answers = subprocess.run(
                [oracle.resolve()], input=req, text=True, capture_output=True, check=True
            ).stdout.splitlines()
            errors = 0
            peak = 0
            for (a, b), want in zip(cases, answers, strict=True):
                old = raw(k, 37)
                fail = want in ("zero", "overflow")
                errors += int(fail)
                expected = old if fail else raw(k, int(want))
                status, actual, cu = execute(binary, raw(t, a) + raw(t, b), old)
                if actual != expected or status != ([0, 11] if fail else None) or cu > maximum:
                    raise ValueError((t, op, a, b, want, expected, status, actual, cu, maximum))
                peak = max(peak, cu)
            yield t, op, len(cases), errors, len(binary), peak, maximum
        print(t, "passed", flush=True)


if __name__ == "__main__":
    out.mkdir(exist_ok=True)
    with (out / "numbers.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("type operation cases rejected bytes peak upper".split())
        for row in run():
            w.writerow(row)
            f.flush()
