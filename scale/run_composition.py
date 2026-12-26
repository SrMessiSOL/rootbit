"""Independent byte-level expectations for checked collections and calls."""

import csv, random
from run_numbers import raw, bounds, build, execute, out, TYPES
from run_integer_programs import compile_program


def seq(t, xs):
    return "".join(raw(t, x) for x in xs)


def word(x):
    return raw("u64", x)


def fits(t, v):
    lo, hi = bounds(t)
    return lo <= v <= hi


def cases():
    rng = random.Random(842)
    for j in range(72):
        n = j % 14
        a, b = rng.choice([(0, n), (0, 0), (2, 1), (1, 5), (0, n + 1), (0, 1)])
        k = rng.choice([-10, 0, 9, 2**31 - 1])
        bias = rng.choice([-8, 7, 2**63 - 1, -(2**63)])
        xs = [rng.randint(-32768, 32767) for _ in range(12)]
        head = raw("i32", k) + raw("i64", bias)
        tail = word(n) + seq("i16", xs)
        old = head + raw("i64", 27) + tail
        err = 13 if n > 12 or not a <= b <= n else 0
        total = 0
        if not err:
            for x in xs[a:b]:
                v = x * k + bias
                total += v
                if not fits("i64", v) or not fits("i64", total):
                    err = 11
                    break
        yield (
            "risk_window",
            "book",
            word(a) + word(b),
            old,
            err,
            old if err else head + raw("i64", total) + tail,
        )
        a, b = rng.choice([(0, 6), (6, 6), (2, 4), (1, 2), (3, 7), (5, 4)])
        inc = rng.choice([0, 1, 255])
        xs = [rng.randint(0, 2**32 - 1) for _ in range(6)]
        if j % 2 == 0:
            xs[3] = 2**32 - 1
        if j == 0:
            a, b, inc = 0, 6, 1
        old = seq("u32", xs)
        err = 13 if not a <= b <= 6 else 0
        if not err:
            for i in range(a, b):
                xs[i] += inc
                if not fits("u32", xs[i]):
                    err = 11
                    break
        yield (
            "sensor_batch",
            "meter",
            word(a) + word(b) + raw("u8", inc),
            old,
            err,
            old if err else seq("u32", xs),
        )
        xs = [-(2**127), 2**127 - 1, 2**64 - 1, -1]
        d = rng.choice([-1, 1, 0, -(2**63), 2**63 - 1])
        n = j % 6
        i = (j // 6) % 5
        old = word(n) + seq("i128", xs)
        err = 13 if not i < n <= 4 else 0
        if not err:
            xs[i] += d
            if not fits("i128", xs[i]):
                err = 11
        yield (
            "ledger_batch",
            "ledger",
            raw("i64", d) + word(i),
            old,
            err,
            old if err else word(n) + seq("i128", xs),
        )
    for n in range(6):
        for k in range(6):
            xs = [-2, 7, 12, -4]
            old = word(n) + seq("i32", xs) + raw("i32", 9)
            err = 13 if n >= 4 or k != n + 1 else 0
            if not err:
                xs[n] = -2147483648
            yield (
                "sample_log",
                "stream",
                raw("i32", -2147483648) + word(k),
                old,
                err,
                old if err else word(k) + seq("i32", xs) + raw("i32", -2147483648),
            )
    for t in TYPES:
        lo, hi = bounds(t)
        for a, b, i in [
            (0, 3, 0),
            (0, 3, 1),
            (0, 3, 2),
            (1, 3, 0),
            (0, 0, 0),
            (1, 3, 2),
            (2, 1, 0),
            (0, 4, 0),
        ]:
            xs = [hi, lo, 1]
            old = seq(t, [0, 1, 0])
            err = 13 if not a <= b <= 3 or i >= b - a else 0
            ys = [0, 1, 0]
            if not err:
                ys[a + i] = xs[a + i]
            yield (
                "copy_" + t,
                "dest",
                word(a) + word(b) + word(i) + seq(t, xs),
                old,
                err,
                seq(t, ys),
            )


def copy(t):
    return build(f"""program copy
checked integers
input a:u64 b:u64 idx:u64 values:{t}[3]
account dest signer mut owned data:{t}[3]
slice src = values[a..b]
slice target = dest.data[a..b]
slice inner = target[0..len(target)]
inner[idx] = src[idx]
accept
""")


if __name__ == "__main__":
    out.mkdir(exist_ok=True, parents=True)
    cache = {}
    with (out / "composition.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("program case bytes status cu upper".split())
        for j, (name, role, args, old, err, want) in enumerate(cases()):
            if name not in cache:
                cache[name] = copy(name[5:]) if name.startswith("copy_") else compile_program(name)
            elf, upper = cache[name]
            status, data, cu = execute(elf, args, old, role)
            if status != ([0, err] if err else None) or data != want or cu > upper:
                raise ValueError((name, j, args, old, err, status, want, data, cu, upper))
            w.writerow([name, j, len(elf), err, cu, upper])
    print(j + 1, "matched")
