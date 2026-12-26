"""Independent bounded integer and list oracles for five programs."""

import csv, random, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from measure import replay, data, pid, out
from rb.compiler import Compiler
from rb.language import Program
from rb import ir
from rb.profile import analyze

M = 2**64 - 1
rng = random.Random(4815)


def vectors(name):
    if name == "portfolio":
        for n, lo, hi in [
            (0, 0, 0),
            (1, 0, 1),
            (128, 0, 128),
            (129, 1, 1),
            (7, 3, 7),
            (4, 3, 2),
            (5, 4, 6),
            (128, 128, 128),
            (1, 0, M),
        ] + [
            (n := rng.randrange(129), rng.randrange(n + 1), rng.randrange(n + 2)) for _ in range(60)
        ]:
            values = list(range(1, 129))
            if n == 1:
                values[0] = M
            old = data(n, *values, 99)
            err = 13 if n > 128 or not lo <= hi <= n else 0
            yield old, data(lo, hi), err, old if err else data(n, *values, sum(values[lo:hi]))
        old = data(2, M, 1, *([0] * 126), 99)
        yield old, data(0, 2), 11, old
    if name == "queue":
        for n, drop in [
            (0, 0),
            (0, 1),
            (1, 1),
            (94, 0),
            (95, 1),
            (95, 96),
            (96, 1),
            (97, 1),
            (5, 9),
            (7, M),
        ] + [(n := rng.randrange(96), rng.randrange(n + 3)) for _ in range(60)]:
            values = list(range(96))
            old = data(n, *values)
            err = 13 if n >= 96 or drop > n + 1 else 0
            if not err:
                live = values[:n] + [901]
                values[n] = 901
                live = live[drop:]
                values[: len(live)] = live
            yield old, data(901, drop), err, old if err else data(len(live), *values)
    if name == "meter":
        for n, lo, hi, step in [
            (0, 0, 0, 0),
            (256, 0, 256, 0),
            (256, 0, 256, 1),
            (256, 1, 255, 1),
            (30, 11, 17, 3),
            (2, 1, 1, 250),
            (0, 0, 1, 1),
            (3, 1, 0, 1),
            (257, 0, 1, 1),
            (3, 0, 3, M),
        ] + [
            (n := rng.randrange(257), rng.randrange(n + 1), rng.randrange(n + 2), rng.randrange(21))
            for _ in range(60)
        ]:
            readings = list(range(256))
            old = data(n) + bytes(readings).hex()
            err = (
                13
                if n > 256 or not lo <= hi <= n
                else 11
                if any(v + step > 255 for v in readings[lo:hi])
                else 0
            )
            if not err:
                readings[lo:hi] = [v + step for v in readings[lo:hi]]
            yield old, data(lo, hi, step), err, data(n) + bytes(readings).hex()
    if name == "credits":
        for n in [0, 1, 2, 64, 65, 128, 129, M] + [rng.randrange(129) for _ in range(62)]:
            values = [rng.randrange(1000) for _ in range(128)]
            if n == 2:
                values[1] = M
            total = 7 + sum(values[:n])
            err = 13 if n > 128 else 11 if total > M else 0
            yield data(7), data(n, *values), err, data(7 if err else total)


def batch_vectors():
    cases = [
        (0, [], 0),
        (0, [1] * 32, 32),
        (0, [1] * 31 + [0], 32),
        (0, [1] * 32, 31),
        (31, [1, 1], 10),
        (32, [1], 0),
        (32, [0], 1),
        (33, [], 0),
        (1, [M], M),
        (0, [M, 1], M),
    ]
    for _ in range(60):
        lots = [rng.randrange(1, 20) for _ in range(rng.randrange(33))]
        cases.append((rng.randrange(33), lots, rng.randrange(300)))
    for filled, lots, stock in cases:
        accepted = [70] * 32
        old = {"stock": data(stock), "receipt": data(filled, *accepted)}
        args = data(len(lots), *lots, *([0] * (32 - len(lots))))
        err = 13 if filled > 32 else 0
        for units in lots:
            if not units:
                err = 201
                break
            if units > stock:
                err = 202
                break
            if filled >= 32:
                err = 13
                break
            stock -= units
            accepted[filled] = units
            filled += 1
        expected = old if err else {"stock": data(stock), "receipt": data(filled, *accepted)}
        yield old, args, err, expected


def records(name, role):
    if name == "dispatch":
        yield from batch_vectors()
    else:
        for old, args, err, expected in vectors(name):
            yield {role: old}, args, err, {role: expected}


def run():
    for name, role in [
        ("portfolio", "book"),
        ("queue", "queue"),
        ("credits", "ledger"),
        ("meter", "samples"),
        ("dispatch", "stock"),
    ]:
        source = Path(__file__).with_name(name + ".root").read_text()
        c = Compiler(Program(ir.encode(source)))
        elf, _ = c.build()
        maximum = analyze(c)["max_instructions"]
        for i, (old, args, err, expected) in enumerate(records(name, role)):
            ix = dict(accounts=[[k, "sw" if k == role else "w"] for k in old], data=args)
            keys = {"payer": "@payer", **{k: "@" + k for k in old}}
            initial = {
                "payer": dict(lamports=10**9),
                **{k: dict(owner="$program", lamports=10**8, data=v) for k, v in old.items()},
            }
            case = dict(
                program=pid,
                keys=keys,
                initial=initial,
                steps=[dict(label=name, payer="payer", ix=[ix])],
            )
            r = replay(case, elf)[0]
            if (
                r["status"] != ([0, err] if err else None)
                or r["cu"] > maximum
                or r["accounts"]["payer"]["lamports"] != 10**9 - r["fee"]
            ):
                raise ValueError((name, i, err, r["status"], r["cu"], maximum))
            for k, want in expected.items():
                a = r["accounts"][k]
                if a["data"] != want or a["lamports"] != 10**8 or a["owner"] != pid:
                    raise ValueError((name, i, k, a["data"][:64], want[:64]))
            yield name, i, len(elf), err, r["cu"], maximum


if __name__ == "__main__":
    rows = list(run())
    out.mkdir(exist_ok=True)
    with (out / "collections.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow("program case bytes status cu upper".split())
        w.writerows(rows)
    print(len(rows), "matched")
