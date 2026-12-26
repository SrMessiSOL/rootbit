"""Replay independent scalar programs and check complete account data."""

from run_numbers import raw, build, execute, out, bounds
from pathlib import Path
import random, csv
import subprocess
import sys


def examples():
    rng = random.Random(414)

    def pick(t):
        lo, hi = bounds(t)
        return rng.choice([lo, hi, 0, 1, rng.randint(lo, hi), rng.randint(lo, hi)])

    def fits(t, v):
        lo, hi = bounds(t)
        return lo <= v <= hi

    for i in range(100):
        p, s, d, b = pick("u64"), pick("i64"), pick("u32"), pick("i128")
        v = b + (p * abs(s) // (d or 1)) * (-1 if s < 0 else 1)
        yield (
            "settlement",
            "trade",
            raw("u64", p) + raw("i64", s) + raw("u32", d),
            raw("i128", b),
            11 if not d or not fits("i128", v) else 0,
            lambda: raw("i128", v),
        )
        a, c = pick("i16"), pick("i8")
        v = a + c
        yield (
            "temperature",
            "sensor",
            raw("i16", a) + raw("i8", c),
            "ab" * 3,
            0 if fits("i16", v) else 11,
            lambda: raw("i16", v) + raw("u8", int(v >= 0)),
        )
        a, b = (
            (pick("u128") if i % 2 else pick("u64")),
            rng.choice([0, 1, 10000, 10001, 500, rng.randrange(10000)]),
        )
        n = a * b
        q, r = divmod(n, 10000)
        yield (
            "royalty",
            "ledger",
            raw("u128", a) + raw("u16", b),
            "ab" * 10,
            31 if b > 10000 else 11 if not fits("u128", n) or not fits("u64", q) else 0,
            lambda: raw("u64", q) + raw("u16", r),
        )
        x, k, b = (
            (1, 3, 2**63 - 3)
            if not i
            else (pick("i32"), rng.choice([0, 1, 32, 33, rng.randrange(32)]), pick("i64"))
        )
        v = b + x * k
        yield (
            "offset",
            "reading",
            raw("i32", x) + raw("u8", k),
            raw("i64", b),
            13 if k > 32 else 0 if fits("i64", v) else 11,
            lambda: raw("i64", v),
        )


def compile_program(name):
    source = Path(__file__).with_name(name + ".root")
    elf, maximum = build(source.read_text())

    def emit(src, suffix, *flags):
        target = out / (name + suffix)
        subprocess.run(
            [
                sys.executable,
                str(source.parents[1] / "rootbit.py"),
                str(src),
                "-o",
                str(target),
                *flags,
            ],
            check=True,
            capture_output=True,
        )
        return target

    encoded = emit(source, ".rbb", "--emit", "rbb")
    for file in (
        emit(source, ".so"),
        emit(source, ".plain.so", "--no-specialize"),
        emit(encoded, ".round.so"),
    ):
        if file.read_bytes() != elf:
            raise ValueError((name, "ELF mismatch", file))
    return elf, maximum


def main():
    out.mkdir(parents=True, exist_ok=True)
    cache = {}
    with (out / "integer-programs.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow("program case bytes status cu upper".split())
        for i, (name, role, args, old, err, expected) in enumerate(examples()):
            if name not in cache:
                cache[name] = compile_program(name)
            elf, maximum = cache[name]
            status, actual, cu = execute(elf, args, old, role)
            if (
                status != ([0, err] if err else None)
                or actual != (old if err else expected())
                or cu > maximum
            ):
                raise ValueError((name, i, args, old, err, status, actual, cu, maximum))
            w.writerow([name, i, len(elf), err, cu, maximum])
    print(i + 1, "cases passed")


if __name__ == "__main__":
    main()
