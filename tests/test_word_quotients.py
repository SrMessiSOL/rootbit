"""Exact floor division with unchanged checked failures and transaction effects.

Compare #111 compact words to frame registers, retaining #109 and #110 controls.
Keep the historical 106 cases separate from new boundaries and seeded inputs.
The digit estimates below describe input properties, not an execution trace.
"""
import argparse
from hashlib import sha256
from importlib.metadata import version
from importlib.util import find_spec
import json
import os
from pathlib import Path
import platform
from random import Random
import unittest

from rb.dispatch import bundle
from tools.profile_elf import profile
import test_quotient_prefix as prior


B = 1 << 32
U64 = (1 << 64) - 1
M = prior.M
SEED = 109321
PROFILES = {
    "prefix": dict(prior.OPTS, skip_quotient_zeros=True),
    "word": dict(prior.OPTS, word_quotients=True),
    "compact": dict(prior.OPTS, word_quotients=True, compact_words=True),
    "frame": dict(prior.OPTS, word_quotients=True, compact_words=True, frame_registers=True),
}
# Signed #111 controls, run 52813938861. ELF digest, original CU, additional CU.
COMPACT_PINS = {
    3: ("b77998abb5fa83b16b9a302f20c78765260c4c094b760eaa0eeb714abdf36909", 41909, 291262),
    4: ("239b69e40865009d09f0d56f037f750569da227cf5e16b9786442e6da837e3b2", 68378, 403977),
}
# Signed #110 controls, run 52809134289.
WORD_PINS = {
    3: "107090b149d29e2e15d99b5cb38340f2a77602d4d3402f0c3816dddd72575ebe",
    4: "739f6a02de39e985d02cef32b150b5ff5fe58c26232f258d78e7360d43cbf3ee",
}


def estimates(tag):
    # D is normalized already. At radix position j, the high two partial
    # dividend digits divided by the high divisor digit estimate qhat.
    # Using all digits in Python gives the true digit independently.
    high = 1 << 127
    for label, tail, raw, excess in (
        ("low limb decides", 1, B - 1, 1),
        ("one addback", B**3 - 1, B // 2, 1),
        ("two addbacks", B**3 - 1, B - 1, 2),
    ):
        den = high + tail
        extra = tail if tag == 4 else 0
        for j in range(4):
            factor = raw * B**j
            partial = high * factor // B**j
            estimate = (partial // B**3) // (den // B**3)
            exact = partial // den
            if not (estimate == raw and 0 <= exact < B and estimate - exact == excess):
                raise ValueError((label, j, estimate, exact))
            yield f"{label} digit {j}", extra, [(high, factor, den - extra, 1)]


def boundaries(tag):
    yield from estimates(tag)
    good = (7, 11, 3, 1)
    for raw in (B, B + 1):
        # The uncapped estimate is too large to be stored in one digit.
        yield f"saturated estimate {raw-B}", 0, [(1 << 127, raw, (1 << 127) + B**3 - 1, 1)]
    for label, x, y, d in (
        ("one word maximum", U64, 1, 1),
        ("one word product", B - 1, B + 1, B - 1),
        ("carry through bit 64", B, B, 1),
        ("high quotient word", U64, U64, 1),
        ("just beyond word divisor", U64, U64, U64 + 1),
        ("all numerator words", M - 1, M, M),
        ("normalized boundary", M, 1 << 127, 1 << 127),
        ("first overflow", M, (1 << 127) + 1, 1 << 127),
    ):
        yield label, 0, [(x, y, d, 1)]
    yield "overflow before second confirmation", 0, [good, (M, M, M - 1, 0)]
    yield "late failure after correction", 0, [good, (1 << 127, B - 1, (1 << 127) + B**3 - 1, 0)]
    if tag == 4:
        for extra in (1, 2, B - 1, B + 1, U64, U64 + 1, B**3, M):
            yield f"129-bit divisor plus {extra}", extra, [(M - 1, M, M, 1)]
        yield "borrowed term crosses u64", 1, [(U64, U64, U64, 1)]
        yield "debt survives second rollback", M, [good, (M, M, 1, 0)]


def seeded(tag, count):
    rng = Random(SEED + tag)
    for i in range(count):
        # Vary the significant width independently. Include dense full
        # products and sums, and divisors just around the quotient-fit test.
        if i % 3 == 0:
            x, y, d, e = (rng.getrandbits(128) for _ in range(4))
        elif i % 3 == 1:
            x, y = rng.getrandbits(128), rng.getrandbits(128)
            d = (x * y >> 128) + rng.randrange(2)
            e = 0
        else:
            widths = (1, 31, 32, 33, 63, 64, 65, 95, 96, 97, 127, 128)
            x, y, d, e = (rng.getrandbits(rng.choice(widths)) for _ in range(4))
        yield f"seeded {i}", e if tag == 4 else 0, [(x, y, d, int(i % 17 != 0))]


def costs(rows):
    return dict(count=len(rows), prefix_cu=sum(r["prefix_cu"] for r in rows),
                word_cu=sum(r["word_cu"] for r in rows),
                compact_cu=sum(r["compact_cu"] for r in rows),
                frame_cu=sum(r["frame_cu"] for r in rows),
                faster=sum(r["delta"] < 0 for r in rows),
                equal=sum(r["delta"] == 0 for r in rows),
                slower=sum(r["delta"] > 0 for r in rows),
                max_increase=max([0] + [r["delta"] for r in rows]))


class WordQuotients(unittest.TestCase):
    def test_opt_in(self):
        route = [(3, prior.REBATE)]
        for opts in (prior.OPTS, PROFILES["prefix"]):
            self.assertEqual(bundle(route, **opts), bundle(route, word_quotients=False, **opts))
        for opts in (dict(word_quotients=True), dict(prior.OPTS, word_quotients=1)):
            with self.assertRaisesRegex(ValueError, "word quotients require typed ranges"):
                bundle(route, **opts)
        with self.assertRaisesRegex(ValueError, "expected one explicit word quotient policy"):
            bundle(route, word_quotients=True, **PROFILES["prefix"])

    def test_preserve_loop_budget(self):
        stmt = "ledger.amount = mul_div_floor(units, rate, scale)"
        for depth in (6, 7):
            loops = "".join(f"for step{i} in 0..1\n" for i in range(depth))
            source = prior.REBATE.replace(stmt, loops + stmt + "\n" + "done\n" * depth)
            routes = [(3, source)]
            control = bundle(routes, **prior.OPTS)
            self.assertEqual(control, bundle(routes, **PROFILES["word"]))

    def test_constant_scale_unchanged(self):
        for factor in (0, 7, U64):
            source = prior.REBATE.replace("units, rate, scale", f"units, {factor}, scale")
            routes = [(3, source)]
            self.assertEqual(bundle(routes, **prior.OPTS), bundle(routes, **PROFILES["word"]))

    @unittest.skipUnless(find_spec("solders"), "requires signed LiteSVM")
    def test_shared_wrong_product(self):
        for tag, source in prior.PROGRAMS.items():
            wrong = source.replace("units, rate, scale", "units, units, scale").replace(
                "shares, value, liquid", "shares, shares, liquid")
            self.assertNotEqual(source, wrong)
            for opts in PROFILES.values():
                image = bundle([(tag, wrong)], **opts)
                with self.assertRaisesRegex(AssertionError, "wrong state fraction"):
                    prior.QuotientPrefix().replay(tag, image, [next(prior.cases(tag))])

    def compare(self, tag, source, samples):
        historical = list(prior.cases(tag))
        self.assertEqual(len(historical), {3: 50, 4: 56}[tag])
        rows = historical + list(boundaries(tag)) + list(seeded(tag, samples))
        self.assertEqual(len({row[0] for row in rows}), len(rows))
        images = {name: bundle([(tag, source)], **opts) for name, opts in PROFILES.items()}
        self.assertNotEqual(images["prefix"], images["word"])
        self.assertEqual(sha256(images["word"]).hexdigest(), WORD_PINS[tag])
        self.assertEqual(sha256(images["compact"]).hexdigest(), COMPACT_PINS[tag][0])
        self.assertLess(len(images["compact"]), len(images["word"]))
        self.assertLessEqual(len(images["frame"]), len(images["compact"]))
        # Each VM replay checks the mathematical integer result, the first
        # error and index, exact account bytes, signature fee and rollback.
        base, word, compact, frame = [prior.QuotientPrefix().replay(tag, im, rows) for im in images.values()]
        self.assertEqual(len(base), len(rows))
        for a, b, c, d in zip(base, word, compact, frame, strict=True):
            old, current, control, new = a.pop("cu"), b.pop("cu"), c.pop("cu"), d.pop("cu")
            self.assertEqual(a, b, a["name"])
            self.assertEqual(b, c, a["name"])
            self.assertEqual(c, d, a["name"])
            self.assertLessEqual(current, old, a["name"])
            self.assertLessEqual(control, current, a["name"])
            self.assertLessEqual(new, control, a["name"])
            a.update(prefix_cu=old, word_cu=current, compact_cu=control, frame_cu=new, delta=new-control)
        groups = {}
        for key, subset in (("original", base[:len(historical)]), ("additional", base[len(historical):])):
            groups[key] = dict(all=costs(subset),
                               accept=costs([c for c in subset if c["error"] is None]),
                               reject=costs([c for c in subset if c["error"] is not None]))
        return dict(tag=tag, source_sha256=sha256(source.encode()).hexdigest(),
                    images={k: dict(bytes=len(im), static=profile(im), sha256=sha256(im).hexdigest())
                            for k, im in images.items()},
                    groups=groups, cases=base)

    @unittest.skipUnless(find_spec("solders"), "requires signed LiteSVM")
    def test_floor_and_rollback(self):
        for tag, source in prior.PROGRAMS.items():
            with self.subTest(tag=tag):
                self.compare(tag, source, 32)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not find_spec("solders"):
        parser.error("signed evidence requires solders")
    run = WordQuotients()
    run.test_opt_in()
    run.test_preserve_loop_budget()
    run.test_constant_scale_unchanged()
    run.test_shared_wrong_product()
    report = dict(revision=os.getenv("HARNESS") or os.getenv("EVIDENCE_SHA") or os.getenv("GITHUB_SHA"),
                  python=platform.python_version(), solders=version("solders"), profiles=PROFILES,
                  seed=SEED, original_seed=prior.SEED, samples_per_program=256,
                  negative_controls=len(PROFILES)*len(prior.PROGRAMS),
                  programs={})
    print("### Signed quotient comparisons\n")
    print("| Program | Set | Cases | Compact to frame ELF bytes | Compact to frame CU | Faster / tied / slower |")
    print("|---|---|---:|---:|---:|---:|")
    for tag, source in prior.PROGRAMS.items():
        name = source.splitlines()[0].split()[1]
        data = report["programs"][name] = run.compare(tag, source, report["samples_per_program"])
        sizes = [data["images"][p]["bytes"] for p in ("compact", "frame")]
        run.assertEqual((data["groups"]["original"]["all"]["compact_cu"],
                         data["groups"]["additional"]["all"]["compact_cu"]), COMPACT_PINS[tag][1:])
        for group, results in data["groups"].items():
            t = results["all"]
            print(f"| {name} | {group} | {t['count']} | {sizes[0]} to {sizes[1]} | "
                  f"{t['compact_cu']} to {t['frame_cu']} | {t['faster']} / {t['equal']} / {t['slower']} |")
            run.assertEqual(t["slower"], 0, (name, group, t))
    print(f"\nOriginal rows reuse all 106 cases from #109. {report['negative_controls']} wrong products detected.")
    for name, data in report["programs"].items():
        for key in ("compact", "frame"):
            static = data["images"][key]["static"]
            print(name, key, "static r10 loads/stores", static["stack_loads"], static["stack_stores"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
