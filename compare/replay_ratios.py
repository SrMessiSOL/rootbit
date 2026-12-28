"""Replay equal numbers of successes and rejections against a pinned external oracle."""
from hashlib import sha256
import json
from pathlib import Path
import random
from struct import pack
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ACCEPTED = "d9bded661fba32dccfad6e3a6f8c301c96a9984f4fa380fd16ca0284596a61f4"
INITIAL = bytes([75])*48
REJECTION = "TransactionErrorInstructionError((0, Tagged(InstructionErrorCustom(1))))"


def probes(reference):
    raw = subprocess.check_output([sys.executable, "-I", "-B", str(ROOT/"compare/full.py"),
                                   str(reference), "--joint", "350035"])
    selected = [line for line in raw.splitlines() if int(line.split(b",")[0]) < 64]
    if len(selected) != 14*64 or sha256(b"\n".join(selected)).hexdigest() != ACCEPTED:
        raise ValueError("joint financial sample changed")
    sys.path.insert(0, str(reference/"vectors"))
    from oracle import KERNELS, oracle
    rng = random.Random(350036)
    seen = set()
    for line in selected:
        values = list(map(int, line.split(b",")))
        operands = values[1:11]
        op = operands[0]
        if tuple(oracle(operands)) != tuple(values[11:]) or values[11] != 1:
            raise ValueError("accepted sample disagrees with oracle")
        yield op, pack("<10Q", *operands), (None, pack("<6Q", *values[11:]))
        n = KERNELS[op][1]
        for attempt in range(500):
            q = operands.copy()
            for k in rng.sample(range(1, n+1), min(1+attempt//5, n)):
                q[k] = rng.choice([0, 1, 2**32, 2**63, 2**64-1]) if rng.randrange(4) else rng.getrandbits(64)
            if tuple(q) not in seen and oracle(q)[0] == 0:
                seen.add(tuple(q))
                yield op, pack("<10Q", *q), (REJECTION, INITIAL)
                break
        else:
            raise ValueError("missing distinct rejection")


def build(out, extra):
    subprocess.run([sys.executable, "-B", "rootbit.py", "--range-opt", "--compact-errors",
                    *extra, "compare/full.root", "-o", str(out)], cwd=ROOT, check=True, stdout=sys.stderr)
    return out.read_bytes()


def replay(reference, out):
    sys.path.insert(0, str(ROOT))
    from tests.test_compact_families import execute
    control = build(out/"control.so", ["--compact-ratios"])
    candidate = build(out/"ratios.so", ["--compact-ratios", "--path-bounds", "--bounded-ratios"])
    if len(candidate) >= len(control) or len(candidate) > 8256:
        raise ValueError("bounded ratio ELF lost its size improvement")
    if sha256(control).hexdigest() != "2ed31c92a614bcc878cfb042462bf5acece5628d8675d5f681ba279ff01bafa5":
        raise ValueError("review new control against the historical range build")
    result = dict(control_bytes=len(control), candidate_bytes=len(candidate),
                  candidate_sha256=sha256(candidate).hexdigest())
    cases = {"commit": [], "rollback": []}
    for op, message, expected in probes(reference):
        before, base = execute(control, message, INITIAL)
        after, cu = execute(candidate, message, INITIAL)
        if before[:2] != expected or after != before or cu > base:
            raise ValueError((op, message.hex(), "effect, error, fee, transaction or CU changed adversely"))
        cohort = "commit" if expected[0] is None else "rollback"
        cases[cohort].append(dict(op=op, tx=sha256(after[3]).hexdigest(), base=base, cu=cu))
    for cohort, rows in cases.items():
        limit = 117521 if cohort == "commit" else 52888
        total = sum(r["cu"] for r in rows)
        if len(rows) != 896 or total > limit:
            raise ValueError((cohort, "historical cost or sample regression"))
        savings = [sum(r["base"]-r["cu"] for r in rows if r["op"] == i) for i in range(1, 15)]
        result[cohort] = dict(control=sum(r["base"] for r in rows), candidate=total,
                              lower=sum(r["cu"] < r["base"] for r in rows), by_selector=savings)
    print(json.dumps(result, indent=2))
    (out/"cases.json").write_text(json.dumps(cases, indent=2)+"\n", encoding="utf8")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        raise SystemExit("run compare/replay_ratios.py <pinned lean-rattle> <new report directory>")
    destination = Path(sys.argv[2]).resolve()
    destination.mkdir(parents=True)
    replay(Path(sys.argv[1]).resolve(), destination)
