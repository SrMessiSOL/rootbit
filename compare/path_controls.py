"""Replay four independent scalar programs and reject any individual regression."""
from pathlib import Path
from hashlib import sha256
from struct import pack
import ast
import csv
import json
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rb import ir
from rb.compiler import Compiler
from rb.language import Program
from tests.test_compact_families import execute

if not __debug__:
    raise RuntimeError("keep the VM assertions enabled")


def build(src, candidate):
    c = Compiler(Program(ir.encode(src)))
    c.fused = c.compact_wide = c.precision = c.tuned = c.global_alloc = True
    c.adaptive = c.paired = c.live_alloc = c.compact_errors = True
    c.range_opt = c.compact_ratios = True
    if candidate:
        c.path_bounds = c.bounded_ratios = True
    return c.build()[0]


def pricing():
    for group, name, op, case, x, y, z, value, expected in csv.reader(Path("suite/vectors.csv").read_text().splitlines()):
        if group == "pricing":
            a = tuple(map(int, (op, x, y, z)))
            yield pack("<BQQQQ", 1, *a), pack("<QQ", 42, int(value)), 0, pack("<QQ", 42, int(expected))
    for op, x, y, z in [(0,0,1,1), (3,1,10001,1), (0,1,1,0), (4,1,1,1)]:
        initial = pack("<QQ", 42, 7)
        yield pack("<BQQQQ", 1, op, x, y, z), initial, 1, initial


def amm():
    for group, name, *raw in csv.reader(Path("defi/vectors.csv").read_text().splitlines()):
        if group == "amm":
            scale, op, x, y, z, *rest = map(int, raw)
            initial = pack("<5Q", 42, *rest[:4])
            after = pack("<5Q", 42, *rest[4:8])
            yield pack("<BQQQQ", 1, op, x, y, z), initial, 0, after
            yield pack("<BQQQQ", 1, op, rest[-2], rest[-1], z), initial, 1, initial


def legacy(name):
    # Read the original Rootbit string from the earlier error-profile suite.
    tree = ast.parse(Path("tests/test_error_profiles.py").read_text())
    text, = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
             and isinstance(n.value, str) and n.value.startswith("program " + name + "\n")]
    return text


def allocation():
    top = 2**64 - 1
    rng = random.Random(180431)
    cases = [(0, 1, 0), (top, 0, top), (top, top-1, 1), (51, 2, 3)]
    cases.extend((rng.getrandbits(64), rng.getrandbits(63), rng.getrandbits(63)) for _ in range(128))
    for weight, supply, units in cases:
        share = weight*units//(supply+units)
        for floor in (share, min(top, share+1)):
            initial = pack("<QQ", weight, supply)
            expected = 431 if floor > share else 0
            after = initial if expected else pack("<QQ", weight-share, supply)
            yield pack("<QQ", units, floor), initial, expected, after


def exchange():
    rng = random.Random(918)
    cases = [(1, 1, 0), (2, 5, 100), (3, 1 << 63, 1 << 60)]
    cases.extend((rng.randrange(1, 2**62), rng.getrandbits(64), rng.getrandbits(62)) for _ in range(100))
    for left, right, deposit in cases:
        net = deposit - deposit//100
        payout = right*net//(left+net)
        for limit in (payout, payout+1):
            expected = 913 if payout == 0 else 914 if payout < limit else 0
            initial = pack("<QQ", left, right)
            after = initial if expected else pack("<QQ", left+deposit, right-payout)
            yield pack("<QQ", deposit, limit), initial, expected, after


def measure(name, src, vectors, n):
    images = [build(src, b) for b in (False, True)]
    groups = {"accepted": [], "rejected": []}
    for idx, (data, initial, error, final) in enumerate(vectors()):
        (before, base), (after, cu) = [execute(image, data, initial) for image in images]
        expected = f"TransactionErrorInstructionError((0, Tagged(InstructionErrorCustom({error}))))" if error else None
        if before != after or before[:2] != (expected, final):
            raise ValueError((name, idx, "changed transaction, fee, state or error", before[:2], after[:2], expected, final))
        groups["rejected" if error else "accepted"].append((base, cu))
    if sum(map(len, groups.values())) != n:
        raise ValueError((name, "incomplete controls"))
    result = dict(program=name, source=sha256(src.encode()).hexdigest(), sizes=list(map(len, images)),
                  elfs=[sha256(i).hexdigest() for i in images])
    for k, rows in groups.items():
        result[k] = dict(cases=len(rows), baseline=sum(a for a,b in rows), candidate=sum(b for a,b in rows),
                         cheaper=sum(b<a for a,b in rows), slower=sum(b>a for a,b in rows),
                         worst=max((b-a for a,b in rows),default=0))
    print(json.dumps(result), flush=True)
    return len(images[1]) > len(images[0]) or any(b>a for rows in groups.values() for a,b in rows)


if __name__ == "__main__":
    workloads = dict(pricing=("suite/src/pricing/program.root",pricing,32),
                     amm=("defi/src/amm/program.root",amm,12),
                     allocation=(None,allocation,264),exchange=(None,exchange,206))
    status = False
    for name in sys.argv[1:] or workloads:
        path, vectors, count = workloads[name]
        src = Path(path).read_text() if path else legacy(name)
        status |= measure(name, src, vectors, count)
    if status:
        raise SystemExit("at least one regression")
