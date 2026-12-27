"""Replay normalized transitions on a common byte-level ABI with a Python oracle."""

import csv, statistics, struct, random
from run_numbers import execute, out, Path, build, ir, Compiler, Program
from run_integer_programs import compile_program

MAX = 2**64 - 1


def rate_cases():
    r = random.Random(8319)
    for i in range(144):
        start = r.choice([-(2**63), -30, 10, 15, 2**63 - 1])
        now = r.choice([start, -10, 9, 11, 2**63 - 1])
        amt = r.choice([0, 1, 2, 20, MAX])
        entries = []
        for k in [0, 1]:
            cap = r.choice([4, 35, MAX])
            window = r.choice([3, 30, 2**32 + 1, MAX])
            entries.append([k, cap, window, r.choice([0, 1, cap]), r.randrange(window)])
        if i < 7:
            start, now, amt = 10, 11, 3
            entries = [[0, 88, 13, 4, 0], [1, 3, 10, 1, 0]]
            if i == 1:
                entries[1][3] = 0
            if i == 2:
                entries[0][2] = 0
            if i == 3:
                now = 10
            if i == 4:
                now = 9
            if i == 5:
                start, now = -(2**63), 2**63 - 1
            if i == 6:
                amt = 100
                entries[1][2] = 0

        def encode(t):
            return struct.pack("<qBQQQQBQQQQ", t, *entries[0], *entries[1])

        old = encode(start)
        err = 6002 if not amt else 0
        if not err and now > start:
            for b in entries:
                if not b[2]:
                    err = 6004
                    break
                added, carry = divmod(b[1] * (now - start) + b[4], b[2])
                b[3] = min(b[1], b[3] + added)
                b[4] = 0 if b[3] == b[1] else carry
        if not err:
            for b in entries:
                b[3] -= 1 if b[0] else amt
                if b[3] < 0:
                    err = 6000
                    break
        yield struct.pack("<qQ", now, amt), old, err, old if err else encode(max(start, now))


def timelock_cases():
    fmt = "<qQQBqBQqQQ"
    for delay in [1, 17, 2592000]:
        for kind in [0, 1]:
            for q in [1, 55, 99, 101]:
                s = [delay, 0, 100, 0, 0, 0, 0, 0, 0, 0]
                for op, now, qty, d, target, rent in [
                    (2, 0, 0, 0, 9, 0),
                    (0, 0, 0, 0, 9, 0),
                    (0, 0, 3, 0, 1, 0),
                    (1, 0, 0, 0, 0, 0),
                    (1, 0, 0, 2592001, 0, 0),
                    (kind, -7, q, 42, 9 if not kind else 0, 0),
                    (kind, 1, q, 1, 7, 0),
                    (2, delay - 8, 0, 0, 9, 0),
                    (2, delay - 7, 0, 0, 8, 0),
                    (2, delay - 7, 0, 0, 9 if not kind else 0, 5),
                    (3, 100, 0, 0, 0, 0),
                    (0, 100, q, 0, 9, 0),
                    (4, 100, 0, 0, 0, 0),
                    (3, 100, 0, 0, 0, 0),
                ]:
                    old = struct.pack(fmt, *s)
                    e = 0
                    if op in (0, 1):
                        if s[3]:
                            e = 6100
                        elif not op and not qty:
                            e = 6004
                        elif not op and target < 2:
                            e = 6005
                        elif op and not 1 <= d <= 2592000:
                            e = 6000
                        else:
                            s[1] += 1
                            s[3:9] = [1, now + s[0], op, qty, d, target]
                    elif not s[3]:
                        e = 6101
                    elif op == 3:
                        s[3] = 0
                    elif op != 2:
                        e = 6102
                    elif now < s[4]:
                        e = 6001
                    elif s[5] == 0:
                        if target != s[8]:
                            e = 6002
                        elif s[2] - s[6] < rent:
                            e = 6003
                        else:
                            s[2] -= s[6]
                            s[9] += s[6]
                            s[3] = 0
                    elif target:
                        e = 6008
                    else:
                        s[0] = s[7]
                        s[3] = 0
                    yield (
                        struct.pack("<BqQqQQ", op, now, qty, d, target, rent),
                        old,
                        e,
                        struct.pack(fmt, *s),
                    )
    for count, now in [(MAX, 0), (0, 2**63 - 1)]:
        old = struct.pack(fmt, 1, count, 100, 0, 0, 0, 0, 0, 0, 0)
        yield struct.pack("<BqQqQQ", 0, now, 7, 0, 9, 0), old, 11, old


def native_checks():
    # A callee must preserve subsequent input loads and propagate failures.
    code = """program test
checked integers
native fn quotient(a:u64,b:u64,c:u64,d:u64) -> u64 = (a * b + c) / d
native fn difference(a:u64,b:u64) -> u64 = a - b
input a:u64 b:u64 c:u64 d:u64
account cell signer mut owned value:u64
cell.value = quotient(a,b,c,d)
cell.value = difference(cell.value,c)
accept
"""
    for text in (code, code.replace("native fn ", "fn ")):
        binary, limit = build(text)
        for a, b, c, d in [
            (2, 3, 4, 2),
            (1, 1, 7, 4),
            (MAX, 1, 1, 2),
            (2, 1, 0, 0),
            (MAX, 2, 0, 2),
            (MAX, 1, 0, 1),
        ]:
            n = a * b + c
            want = None if n > MAX or d == 0 or n // d < c else n // d - c
            status, data, cu = execute(
                binary, struct.pack("<4Q", a, b, c, d).hex(), struct.pack("<Q", 42).hex()
            )
            if (
                status != ([0, 11] if want is None else None)
                or data != struct.pack("<Q", 42 if want is None else want).hex()
                or cu > limit
            ):
                raise ValueError((a, b, c, d, status, data, cu, limit))


def main():
    native_checks()
    with (out / "ports.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("name implementation case bytes status cu".split())
        for name, vectors in [
            ("rate_limit", list(rate_cases())),
            ("timelock", list(timelock_cases())),
        ]:
            text = Path(__file__).with_name(name + ".root").read_text()
            for mode in ("native", "expanded", "rust", "anchor"):
                limit = None
                if mode == "native":
                    binary, limit = compile_program(name)
                    c = Compiler(Program(ir.encode(text)))
                    c.build()
                    if not any(op == 0x85 and reg == 1 for op, _, reg, *_ in c.insns):
                        raise ValueError("local call missing")
                elif mode == "expanded":
                    binary, limit = build(text.replace("native fn ", "fn "))
                else:
                    binary = (out / f"{name}-{mode}.so").read_bytes()
                costs = []
                for j, (args, old, error, want) in enumerate(vectors):
                    status, actual, cu = execute(binary, args.hex(), old.hex())
                    if (
                        status != ([0, error] if error else None)
                        or actual != want.hex()
                        or (limit and cu > limit)
                    ):
                        raise ValueError(
                            (name, mode, j, error, status, want.hex(), actual, cu, limit)
                        )
                    w.writerow([name, mode, j, len(binary), error, cu])
                    costs.append(cu)
                print(
                    name,
                    mode,
                    len(costs),
                    len(binary),
                    sum(not row[2] for row in vectors),
                    statistics.median(costs),
                    max(costs),
                    flush=True,
                )


if __name__ == "__main__":
    main()
