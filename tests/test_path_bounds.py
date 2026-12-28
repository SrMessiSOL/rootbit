"""Check the limits of path-local scalar proofs against the signed VM."""
from hashlib import sha256
from importlib.util import find_spec
from struct import pack
import unittest

from rb import ir
from rb.bounded import certificate
from rb.compiler import Compiler, compile_program
from rb.language import Program

STRICT = """program units
input x:u64 cap:u64 endok:u64
account out signer mut owned value:u64
out.value = 3
require x >= 100 else 401
require cap >= 100 else 402
require cap <= 90000000000 else 403
var principal = x
if cap < x
principal = cap
end
let net = principal-principal/100
var q = net*10000/10070
for i in 0..2
if q > 1000
q = q-1
end
done
let divisor = 17000000000+q
let price = muldiv_strict(q,777000000000000,divisor)
out.value = price
require endok == 1 else 404
accept
"""
LOOP = """program billed
checked integers
native fn step(v:u64) -> u64 = v + 1
input count:u64 d:u64 mode:u8 late:u8
account out signer mut owned value:u64
out.value = 1
var denom:u64 = d
var total:u64 = 0
for i in 0..count limit 4
    if mode == 2
        break
    end
    require i < 4 else 811
    total = total + step(i) / denom
    if mode == 1
        denom = 0
    end
done
out.value = total
if mode == 3
    out.value = step(d)
end
if mode == 4
    out.value = 12 / count
end
require late == 1 else 812
accept
"""
REPEATED = """program units
checked integers
input x:u64 y:u64 d:u64 endok:u8
account out signer mut owned a:u64 b:u64 c:u64
out.a = 11
require x > 0 else 721
let first:u64 = x / d
require first > 0 else 722
let second:u64 = y / d
let rest:u64 = x % d
out.a = first
out.b = second
out.c = rest
require endok == 1 else 723
accept
"""
PROFILE = dict(compact_math=True, typed_ranges=True, register_alloc=True)
MAX = (1 << 64) - 1


def legacy(src, level):
    c = Compiler(Program(ir.encode(src)))
    c.compact_errors = c.range_opt = c.fused = c.compact_wide = True
    c.precision = c.tuned = c.global_alloc = c.adaptive = c.live_alloc = c.paired = True
    c.compact_ratios = True
    c.path_bounds = level >= 1
    c.bounded_ratios = level >= 2
    image = c.build()[0]
    return image, c.ratios


class Facts(unittest.TestCase):
    def test_explicit_profiles(self):
        blob = ir.encode(REPEATED)
        for flags in (dict(path_bounds=1), dict(path_bounds=True), dict(bounded_ratios=True)):
            with self.assertRaisesRegex(ValueError, "path bounds"):
                compile_program(blob, **flags)
        with self.assertRaisesRegex(ValueError, "path bounds"):
            compile_program(blob, optimize=False, path_bounds=True, **PROFILE)

    def test_rebuilds_use_the_exact_options(self):
        from rb.dispatch import bundle
        from rb.checks.check_bundle import check_bundle
        from rb.checks.check_writes import check_writes

        options = dict(PROFILE, path_bounds=True, bounded_ratios=True)
        source = REPEATED.replace("input x:", "input tag:u8 x:")
        routes = [(4, source)]
        image = bundle(routes, **options)
        report = check_bundle(routes, image, direct_fields=True, **options)
        self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
        with self.assertRaises(ValueError):
            check_bundle(routes, image, direct_fields=True, **PROFILE)
        dynamic = """program entries
checked integers
input offset:u64 ink:u64
account sheet signer mut owned prefix count:u64
require offset > 0
require offset <= 128
store64(tail(sheet), offset * 8, ink)
accept
"""
        report = check_writes(dynamic, **options)
        image = compile_program(ir.encode(dynamic), **options)[0]
        self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
        self.assertEqual(len(report["sites"]), 1)

    def test_loop_scope_restores_outer_facts(self):
        from rb.typed_ranges import Facts
        facts = Facts(Program(ir.encode(LOOP)))
        outer = facts.ranges.copy()
        facts.enter()
        facts.loop_index(["for", "i", "in", "0", ".", ".", "count", "limit", "4"])
        self.assertEqual(facts.ranges["i"], (0, 3))
        self.assertEqual(facts.ranges["count"], (1, 4))
        self.assertTrue(facts.ranges["gt", "count", "i"])
        facts.enter()
        facts.loop_index(["for", "j", "in", "0", ".", ".", "7"])
        self.assertEqual(facts.ranges["j"], (0, 6))
        facts.leave()
        self.assertNotIn("j", facts.ranges)
        self.assertIn("i", facts.ranges)
        facts.leave()
        self.assertEqual(facts.ranges, outer)

    def test_loop_writes_still_match_the_checked_elf(self):
        from rb.checks.check_writes import check_writes
        src = """program entries
checked integers
input count:u64 ink:u64
account sheet signer mut owned prefix count:u64
for i in 0..count limit 4
    store64(tail(sheet), i * 8, ink)
done
accept
"""
        for flag in (False, True):
            report = check_writes(src, path_bounds=flag, **PROFILE)
            image = compile_program(ir.encode(src), path_bounds=flag, **PROFILE)[0]
            self.assertEqual(report["elf_sha256"], sha256(image).hexdigest())
            self.assertEqual(len(report["sites"]), 1)

    def test_fallback(self):
        for args in ((0, 9, 80, 15), (1, MAX, 10, 1), (1, 1 << 63, 1, 15),
                     (1, 9, MAX, 1 << 50), (2, 1, 30, 10)):
            self.assertIsNone(certificate(*args))

    @unittest.skipUnless(find_spec("z3"), "requires solver")
    def test_limits_and_alias_lifetime(self):
        self.assertNotIn("muldiv_strict", legacy(STRICT, 2)[1])
        for edited in (
                STRICT.replace("let price", "q = q - 1\nlet price"),
                STRICT.replace("let price", "if endok > 0\nq = 0\nend\nlet price"),
                STRICT.replace("let divisor", "var divisor").replace("let price", "divisor = cap\nlet price"),
                STRICT.replace("if cap < x", "principal = endok\nif cap < x"),
                STRICT.replace("require cap <= 90000000000 else 403\n", ""),
                STRICT.replace("let divisor", "q = endok\nlet divisor")):
            with self.subTest(edited=edited):
                self.assertIn("muldiv_strict", legacy(edited, 2)[1])


@unittest.skipUnless(find_spec("solders") and find_spec("z3"), "requires signed VM and solver")
class Executions(unittest.TestCase):
    def check(self, pair, data, initial, error, value):
        from tests.test_compact_families import execute
        (control, cost), (result, cu) = (execute(image, data, initial) for image in pair)
        self.assertEqual(control, result)
        self.assertLessEqual(cu, cost)
        if error:
            self.assertIn(f"Custom({error})", result[0])
            self.assertEqual(result[1], initial)
        else:
            self.assertEqual(result[:2], (None, value))
        return cost-cu

    def test_join_and_expanded_iterations(self):
        pair = [legacy(STRICT, level)[0] for level in (0, 2)]
        self.assertLess(len(pair[1]), len(pair[0]))
        initial = pack("<Q", 81)
        saved = 0
        for x in (0, 99, 100, 1016, 1017, 1 << 32, 90000000000, MAX):
            for cap in (0, 100, 1017, 90000000000, 90000000001):
                q = (min(x, cap) - min(x, cap)//100)*10000//10070
                for _ in range(2):
                    q -= int(q > 1000)
                price = (q*777000000000000-1)//(q+17000000000)
                for ok in (0, 1):
                    error = 401 if x < 100 else 402 if cap < 100 else 403 if cap > 90000000000 else 404 if not ok else 0
                    saved += self.check(pair, pack("<QQQ", x, cap, ok), initial, error,
                                        None if error else pack("<Q", price))
        self.assertGreater(saved, 0)

    def test_native_index_lifetime_and_shared_function(self):
        # A call outside the loop also accepts full-width arguments. Its
        # final overflow check must survive even when loop calls are total.
        pair = [compile_program(ir.encode(LOOP), path_bounds=flag, **PROFILE)[0]
                for flag in (False, True)]
        self.assertLess(len(pair[1]), len(pair[0]))
        initial = pack("<Q", 99)
        for count, divisor, mode, accepted, error, output in (
                (0, 0, 0, 1, 0, 0),       # zero trip
                (0, 1, 4, 1, 11, 0),      # no positive bound after done
                (5, 0, 0, 0, 13, 0),      # capacity before any division
                (4, 0, 2, 1, 0, 0),       # break before use
                (4, 0, 0, 0, 11, 0),      # failing first iteration
                (1, 1, 1, 1, 0, 1),
                (2, 1, 1, 0, 11, 0),      # divisor changed on the back edge
                (4, 1, 0, 1, 0, 10),
                (4, 1, 0, 0, 812, 0),     # late failure rolls back both stores
                (4, MAX, 3, 1, 11, 0),    # unbounded caller overflows
                (1, MAX-1, 3, 1, 0, MAX)):
            with self.subTest(count=count, divisor=divisor, mode=mode, accepted=accepted):
                delta = self.check(pair, pack("<QQBB", count, divisor, mode, accepted),
                                   initial, error, pack("<Q", output))
                if count == 4 and mode == 0 and divisor == 1:
                    self.assertGreater(delta, 0)

    def test_only_dominating_divisor_checks(self):
        initial = pack("<3Q", 1, 2, 3)
        for change in (False, True):
            src = REPEATED
            if change:
                src = src.replace("d:u64 endok", "input_d:u64 endok").replace(
                    "let first", "var d:u64 = input_d\nlet first").replace(
                    "let second", "if endok == 0\n    d = 0\nend\nlet second")
            pair = [compile_program(ir.encode(src), path_bounds=flag, **PROFILE)[0] for flag in (False, True)]
            if not change:
                self.assertLess(len(pair[1]), len(pair[0]))
            for x, d in ((0, 0), (5, 0), (1, 2), (5, 2), (MAX, MAX), (MAX, 1)):
                for ok in (0, 1):
                    error = 721 if not x else 11 if not d else 722 if x < d else (11 if change else 723) if not ok else 0
                    self.check(pair, pack("<QQQB", x, MAX, d, ok), initial, error,
                               None if error else pack("<3Q", x//d, MAX//d, x%d))


def independent():
    from scale.matrix import simple, medium, advanced
    from scale.matrix.run import measure_pair
    from pathlib import Path
    rows = []
    native_gains = 0
    for p in (*simple.programs(), *medium.programs(), *advanced.programs()):
        source = Path(p.path).read_bytes()
        blob = ir.encode(source.decode("utf8"))
        pair = tuple(compile_program(blob, compact_ratios=True, path_bounds=flag, bounded_ratios=flag,
                                     word_proofs=True, **PROFILE)[0] for flag in (False, True))
        row = measure_pair(p, source, pair, {})
        saved = [x["base_cu"]-x["test_cu"] for x in row["cases"]]
        if min(saved) < 0 or len(pair[0]) < len(pair[1]):
            raise ValueError((p.number, "path bounds regression"))
        rows.append((p.name, len(pair[0])-len(pair[1]), sum(saved), sum(v > 0 for v in saved)))
        if len(pair[1]) < len(pair[0]) and any(v > 0 for v in saved):
            native_gains += int(any(stmt[0] in ("for", "while") for _, stmt in Program(blob).body))
        print(p.number, *rows[-1], *(sha256(b).hexdigest() for b in pair))
    if native_gains < 2:
        raise ValueError("need two independent native loop gains")
    if len(rows) != 49 or sum(b > 0 and cu > 0 for _, b, cu, _ in rows) < 2:
        raise ValueError("insufficient independent gains")


if __name__ == "__main__":
    independent()
