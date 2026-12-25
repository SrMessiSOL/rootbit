"""Signed differential replay. Only the generators know the examples' layouts."""
from collections import Counter
from hashlib import sha256
import itertools
import json
from pathlib import Path
import struct
import sys
from compare import build, replay, PIN
from source import Program
import r0

HERE = Path(__file__).resolve().parent
MAX = 2**64 - 1


def row(raw, *args, owner="P", writable=True, signed=False):
    return dict(initial=dict(data=raw.hex(), owner=owner), tx=[
        dict(data=a.hex(), roles=["S"], signer=["S"] if signed else [],
             writable=["S"] if writable else []) for a in args])


def portfolio(root):
    example, = json.loads((root / "examples/v24/portfolio.json").read_text())
    def state(xs, last):
        return struct.pack("<4QB", *xs, last)
    def payload(i, side, amount):
        return struct.pack("<BBQ", i, side, amount)
    args = example["inputs"]
    book = example["accounts"]["book"]
    initial = [book[f"amounts__{n}"] for n in range(4)]
    before = state(initial, book["last"])
    first = row(before, payload(args["index"], args["side"], args["amount"]))
    final = dict(book)
    final.update({k.split(".")[1]: v for k,v in example["expect"].items()})
    first["gold"] = [None, example["status"],
                     state([final[f"amounts__{n}"] for n in range(4)], final["last"]).hex()]
    yield "published", first
    for i, side, amount, start in itertools.product(
            [0,1,2,3,4,255], [0,1,2,255], [0,1,500,501,MAX], [0,MAX-999,MAX]):
        yield "grid", row(state([start, start, start, start], 1), payload(i, side, amount))
    for i, side, n in itertools.product(range(4), [0,1], [0,1,499,500]):
        values = [2, 7, 11, 43]
        case = row(state(values,1-side), payload(i,side,n))
        values[i] += 2*n
        case["gold"] = [None,0,state(values,side).hex()]
        yield "distinct" if i else "first", case
    good = payload(0,1,1)
    yield "stored enum", row(state(initial,2), good)
    yield "owner", row(before, good, owner="B")
    yield "readonly", row(before, good, writable=False)
    yield "state length", row(before[:-1], good)
    yield "arg length", row(before, good[:-1])
    yield "two commits", row(before, good, good)
    yield "transaction rollback", row(before, good, payload(2,0,501))
    yield "transaction overflow", row(state([MAX-2,0,0,0],0), good, good)


def bins():
    for i, mode in itertools.product(range(3), range(3)):
        yield "distinct" if i else "first", row(struct.pack("<B3Q",0,3,9,100), struct.pack("<QBB",4,mode,i))
    for slot, mode, delta, start in itertools.product(
            [0,1,2,3,255], [0,2,3], [0,25,26,MAX], [0,MAX]):
        yield "grid", row(struct.pack("<B3Q",1,start,start,start),
                          struct.pack("<QBB",delta,mode,slot))


def counters(cases):
    for c in cases:
        if c["profile"] == "main-counter":
            yield c["id"], c


def exercise(root, name, text, samples):
    program = Program(text)
    mutant = Program(text)
    import ast
    for op, _, rhs in mutant.body:
        if op == "store":
            for field in ast.walk(rhs):
                if isinstance(field, ast.Subscript):
                    field.slice = ast.Constant(value=0)
    binary = build(root, text)
    counts, failures, records = Counter(), [], []
    after_write = 0
    misread = 0
    for i, (label, case) in enumerate(samples):
        case["id"] = str(i)
        result = replay(binary, case, program)
        status = result["observed"][1]
        counts[str(status)] += 1
        ref = r0.evaluate(None, case["initial"], case["tx"], program=program)
        if status and ref["writes"]:
            after_write += 1
        if "gold" in case:
            result["match"] &= case["gold"] == result["observed"]
        if "expect" in case:
            e = case["expect"]
            result["match"] &= [e["index"],e["status"],e["data"]] == result["observed"]
        if not result["match"]:
            failures.append(dict(label=label, case=case, result=result))
        if label == "distinct":
            # Alter only the interpreter's read address. Keep the store address intact.
            broken = r0.evaluate(None, case["initial"], case["tx"], program=mutant)
            if [broken["index"], broken["status"], broken["data"]] == result["observed"]:
                raise AssertionError("constant read survived")
            misread += 1
        records.append([label,case,result])
    return dict(name=name, elf_bytes=len(binary), elf_sha256=sha256(binary).hexdigest(),
                rows=len(records), constant_read_detected=misread, status=dict(counts), failed_after_model_write=after_write,
                replay_sha256=sha256(json.dumps(records,sort_keys=True).encode()).hexdigest(),
                published=records[0][2] if records[0][0]=="published" else None,
                mismatches=failures)


def main(root, corpus):
    cases = r0.load(corpus.read_text())
    jobs = [("counter", root/"rb/templates/counter.root", counters(cases)),
            ("portfolio", root/"examples/v24/portfolio.root", portfolio(root)),
            ("bins", HERE/"bins.root", bins())]
    rows = [exercise(root, label, path.read_text("utf8"), stream) for label,path,stream in jobs]
    if any(not r["rows"] for r in rows):
        raise ValueError("empty replay")
    print(json.dumps(dict(main=PIN, programs=rows), indent=2))
    if any(r["mismatches"] for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
