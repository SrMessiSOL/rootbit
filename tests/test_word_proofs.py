"""An external field oracle for rounded and bounded-loop products."""
import ast
from random import Random
from struct import pack
import unittest

from rb import ir
from rb.checked_wide import ProductWord, specialize
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.language import Program
from scale.matrix.frames import updated
from test_compact_families import LiteSVM, execute, word


MAX = 2**64 - 1
INITIAL = bytes(range(1, 33))
CARTONS = """program cartons
checked integers
input items:u64 volume:u64 charge:u64
account inventory signer mut owned sentinel:u64 cost:u128 reserve:u64
let total:u128 = (u128(items) * u128(volume) + 999) / 1000
require total <= 18446744073709551615 else 37
inventory.cost = total * u128(charge)
require charge != 17 else 38
accept
"""
POWER = """program power
checked integers
input count:u64 reading:u128 factor:u64
account meter signer mut owned stamp:u64 total:u128 notes:u64
for i in 0..4
    if i < count
        let units:u128 = reading
        require units <= 18446744073709551615 else 77
        meter.total = u128(factor) * units
    end
done
accept
"""


def build(source, policy):
    return compile_program(ir.encode(source), typed_ranges=True, register_alloc=True, word_proofs=policy)[0]


def products(program, protected=()):
    body, _ = specialize(program, protected, word_proofs=True)
    return sum(isinstance(row[-1], ProductWord) and row[-1].high for _, row in body)


class ProofScope(unittest.TestCase):
    def test_policy(self):
        for arg in (True, 1):
            with self.assertRaisesRegex(ValueError, "word proofs"):
                compile_program(ir.encode(CARTONS), word_proofs=arg)
            with self.assertRaisesRegex(ValueError, "word proofs"):
                bundle([(0, CARTONS)], word_proofs=arg)
        self.assertEqual(compile_program(ir.encode(CARTONS), typed_ranges=True,
                                         register_alloc=True)[0], build(CARTONS, False))

    def test_premises(self):
        program = Program(ir.encode(POWER))
        self.assertEqual(products(program), 1)
        i = next(i for i, (_, r) in enumerate(program.body) if r[0] == "require" and r[-1] == "77")
        self.assertEqual(products(program, {program.body[i][0]}), 0)
        for change in ("limit", "mutable", "live", "order"):
            program = Program(ir.encode(POWER))
            if change == "limit":
                for j in (i-14, i-11):
                    program.body[j][1][-1].comparators[0].value -= 1
            elif change == "mutable":
                program.body[i-16][1][0] = "var"
            elif change == "live":
                flag = program.body[i][1][1].left.id
                program.body.insert(i+1, (90, ["let", "saved", "=", ast.Name(flag, ast.Load())]))
            else:
                program.body[i-3][1][-1] = ast.Constant(0)
            self.assertEqual(products(program), 0, change)

    def test_opaque_bytes_and_invalid_frames(self):
        self.assertEqual(updated(INITIAL, count=(8, 2, 0)), INITIAL[:8] + bytes(2) + INITIAL[10:])
        for field in ((31, 2, 0), (-1, 1, 0), (7, 4, 0), (8, 1, 256), (0, 8, -1)):
            with self.assertRaises(ValueError):
                updated(INITIAL, first=(0, 8, 0), second=field)


@unittest.skipIf(LiteSVM is None, "install solders")
class WordProofVM(unittest.TestCase):
    def compare(self, source, vectors, *, smaller=True):
        before, after = (build(source, x) for x in (False, True))
        if smaller:
            self.assertLess(len(after), len(before))
        saved = 0
        for data, outcome in vectors:
            old, base = execute(before, data, INITIAL)
            actual, cost = execute(after, data, INITIAL)
            self.assertEqual(old, actual)
            self.assertLessEqual(cost, base)
            saved += base - cost
            if isinstance(outcome, int):
                self.assertIn(f"Custom({outcome})", actual[0])
                self.assertEqual(actual[1], INITIAL)
            else:
                self.assertEqual(actual[:2], (None, outcome))
        if smaller:
            self.assertGreater(saved, 0)

    def test_round_then_charge(self):
        rng = Random(8703)
        cases = [(MAX, 1000, MAX), (MAX, 1001, 17), (MAX, MAX, MAX), (MAX, 1000, 17)]
        cases += [(x, 1, 5) for x in (0, 1, 999, 1000, 1001)]
        cases += [(rng.getrandbits(64), rng.randrange(1, 3000), rng.getrandbits(64)) for _ in range(64)]

        def vectors():
            for items, volume, charge in cases:
                total = (items * volume + 999) // 1000
                yield pack("<3Q", items, volume, charge), (
                    37 if total > MAX else 38 if charge == 17 else
                    updated(INITIAL, cost=(8, 16, total * charge)))
        self.compare(CARTONS, vectors())

    def test_per_iteration(self):
        def vectors():
            for count in (0, 1, 3, 4):
                for value in (0, 1, MAX, MAX+1, MAX**2):
                    yield word(count, 64) + word(value) + word(MAX, 64), (
                        INITIAL if count == 0 else 77 if value > MAX else
                        updated(INITIAL, total=(8, 16, MAX * value)))
        self.compare(POWER, vectors())

    def test_no_fact_at_join_or_exit(self):
        prefix = POWER.split("for i")[0] + "let units:u128 = reading\n"
        guard = "    require units <= 18446744073709551615 else 77\n"
        write = "meter.total = u128(factor) * units\n"
        for path in ("if count > 0\n"+guard+"end\n"+write,
                     "if count > 0\n"+guard+"else\n    "+write+"end\n",
                     "for i in 0..4\n    if count == 0\n        break\n    end\n"+guard+"done\n"+write):
            source = prefix + path + "accept\n"
            self.assertEqual(products(Program(ir.encode(source))), 0)
            inputs = word(0, 64) + word(MAX+1) + word(3, 64)
            self.compare(source, [(inputs, updated(INITIAL, total=(8, 16, 3*(MAX+1))))], smaller=False)
