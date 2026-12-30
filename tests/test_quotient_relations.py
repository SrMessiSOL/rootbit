"""Constant division and remainder in checked unsigned scalar expressions."""
import ast
from hashlib import sha256
from importlib.util import find_spec
import json
from random import Random
from struct import pack
import unittest

from rb import ir
from rb.compiler import Compiler, compile_program
from rb.language import Program
from rb.relational_bounds import RelationalBounds


MAX = 2**64 - 1
LOTS = """program settle_lots
checked integers
input budget:u64 settle:u64
account result signer mut owned filled:u64 residual:u64
let lots:u64 = budget / 7
let spent:u64 = lots * 7
result.filled = spent
require settle == 1 else 761
result.residual = budget - spent
accept
"""
CREDIT = """program credit
checked integers
input gross:u64 waiver:u64
account wallet signer mut owned total:u64 held:u64
var hold:u64 = gross % 100
if waiver == 1
    hold = 0
end
let grant:u64 = gross - hold
wallet.held = hold
wallet.total = wallet.total + grant
require waiver <= 1 else 762
accept
"""


def expr(text):
    return ast.parse(text, mode="eval").body


class Policy(unittest.TestCase):
    def test_explicit_opt_in(self):
        blob = ir.encode(LOTS)
        self.assertEqual(compile_program(blob), compile_program(blob, quotient_relations=False))
        for options in (dict(quotient_relations=True),
                        dict(quotient_relations=1, relational_bounds=True, typed_ranges=True)):
            with self.assertRaisesRegex(ValueError, "quotient relations"):
                compile_program(blob, **options)


@unittest.skipUnless(find_spec("z3"), "requires Z3")
class Relations(unittest.TestCase):
    def analysis(self, **kwargs):
        return RelationalBounds(Program(ir.encode(LOTS)), quotient_relations=True, **kwargs)

    def test_divisor_must_be_a_positive_literal(self):
        for op in ("/", "%"):
            for divisor in ("0", "settle", "(1 + 1)"):
                rel = self.analysis()
                rel.before(["let", "part", "=", expr(f"budget {op} {divisor}")], 1)
                self.assertFalse(rel.active)
                rest = expr("budget - part")
                rel.before(["let", "rest", "=", rest], 2)
                self.assertFalse(rel.safe(rest))
            for divisor in (1, 7, MAX):
                rel = self.analysis()
                rel.before(["let", "part", "=", expr(f"budget {op} {divisor}")], 1)
                rest = expr("budget - part")
                rel.before(["let", "rest", "=", rest], 2)
                self.assertTrue(rel.safe(rest))

    def test_failed_intermediate_cannot_justify_itself(self):
        rel = self.analysis()
        quotient = expr("(budget + 1) / 7")
        rel.before(["let", "lots", "=", quotient], 1)
        self.assertFalse(rel.safe(quotient.left))
        self.assertFalse(rel.safe(quotient))

    def test_fresh_account_read_and_branch_reassignment(self):
        rel = self.analysis()
        rel.before(["let", "part", "=", expr("result.filled % 7")], 1)
        rel.before(["result", ".", "filled", "=", expr("0")], 2)
        diff = expr("result.filled - part")
        rel.before(["let", "rest", "=", diff], 3)
        self.assertTrue(rel.active)
        self.assertFalse(rel.safe(diff))
        rel = self.analysis()
        rel.before(["var", "part", "=", expr("budget % 7")], 1)
        rel.before(["if", expr("settle == 1")], 2)
        rel.before(["part", "=", expr("1")], 3)
        rel.before(["end"], 4)
        diff = expr("budget - part")
        rel.before(["let", "rest", "=", diff], 5)
        self.assertTrue(rel.active)
        self.assertFalse(rel.safe(diff))

    def test_unknown_keeps_the_check(self):
        rel = self.analysis(work_limit=1)
        diff = expr("budget - (budget / 7) * 7")
        rel.before(["let", "rest", "=", diff], 1)
        self.assertFalse(rel.safe(diff))
        self.assertEqual(rel.unknown, 1)
        self.assertFalse(rel.proofs)


def pair(x, y):
    return pack("<QQ", x, y)


def cases(lots):
    # Integer oracles deliberately compute the complementary quantity first.
    rng = Random(11407)
    values = [0, 1, 6, 7, 8, 99, 100, 101, 2**32, MAX-1, MAX]
    values.extend(rng.getrandbits(64) for _ in range(24))
    for i, amount in enumerate(values):
        for mode in (0, 1, 2):
            start = 5 if i % 2 == 0 else MAX - 100
            before = [pair(start, 13)]
            if lots:
                dust = amount % 7
                after = pair(amount - dust, dust)
                code = None if mode == 1 else 761
            else:
                credited = amount if mode == 1 else (amount // 100) * 100
                total = start + credited
                code = 11 if total > MAX else 762 if mode > 1 else None
                after = None if code else pair(total, amount - credited)
            yield (f"case-{i}-{mode}", before, [pair(amount, mode)],
                   before if code else [after], (0, code) if code else None)
    initial = [pair(1, 13)]
    yield ("late", initial, [pair(104, 1), pair(120, 2)], initial, (1, 761 if lots else 762))
    yield ("short", initial, [b""], initial, (0, 8))


@unittest.skipUnless(find_spec("z3") and find_spec("solders"), "requires Z3 and LiteSVM")
class SignedRelations(unittest.TestCase):
    def test_first_failure_and_unproved_divisor(self):
        from scale.matrix.unified import TRIAL
        from tests import test_fixed_layout

        vm = test_fixed_layout.LayoutVM()
        initial = [pair(3, 4)]
        for replacement, args in (("budget / settle", (12, 0)),
                                  ("(budget + 1) / 7", (MAX, 0)),
                                  ("budget % settle", (11, 0))):
            blob = ir.encode(LOTS.replace("budget / 7", replacement))
            case = ("error-before-settlement", initial, [pair(*args)], initial, (0, 11))
            for enabled in (False, True):
                vm.run_case(compile_program(blob, **TRIAL, quotient_relations=enabled)[0], case)

    def test_signed_profiles(self):
        import z3
        from scale.matrix.unified import TRIAL
        from tests import test_fixed_layout

        vm = test_fixed_layout.LayoutVM()
        profiles = dict(control=TRIAL, proof=dict(TRIAL, quotient_relations=True),
                        reuse=dict(TRIAL, source_reuse=True),
                        combined=dict(TRIAL, quotient_relations=True, source_reuse=True))
        for name, source, wrong in (
            ("lots", LOTS, LOTS.replace("budget - spent", "budget + 1")),
            ("credit", CREDIT, CREDIT.replace("wallet.held = hold", "wallet.held = 0")),
        ):
            blob = ir.encode(source)
            images = {}
            for label, policy in profiles.items():
                image = compile_program(blob, **policy)[0]
                compiler = Compiler(Program(blob))
                for key, flag in policy.items():
                    setattr(compiler, key, flag)
                self.assertEqual(image, compiler.build()[0])
                if policy.get("quotient_relations"):
                    proofs = compiler.relational_report["proofs"]
                    self.assertTrue(any(" - " in p["expression"] for p in proofs), proofs)
                    for proof in proofs:
                        solver = z3.Solver()
                        solver.from_string(proof["smt2"])
                        self.assertEqual(solver.check(), z3.unsat)
                images[label] = image
                broken = compile_program(ir.encode(wrong), **policy)[0]
                # A valid nonzero lot or holdback must be reflected in storage.
                witness = next(c for c in cases(name == "lots")
                               if c[0] == ("case-3-1" if name == "lots" else "case-1-0"))
                with self.assertRaisesRegex(AssertionError, witness[0]):
                    vm.run_case(broken, witness)
            report = {k: dict(elf_bytes=len(v), elf_sha256=sha256(v).hexdigest(),
                              success_cu=0, rejected_cu=0) for k, v in images.items()}
            count = 0
            for case in cases(name == "lots"):
                count += 1
                transaction, reference = vm.run_case(images["control"], case)
                key = "rejected_cu" if case[-1] else "success_cu"
                report["control"][key] += reference
                for label in ("proof", "reuse", "combined"):
                    other, cost = vm.run_case(images[label], case)
                    self.assertEqual(other, transaction)
                    self.assertLessEqual(cost, reference, (name, label, case[0]))
                    report[label][key] += cost
            print("quotient_relations", name, count, json.dumps(report, sort_keys=True), flush=True)
            self.assertEqual(count, 107)
            self.assertLessEqual(len(images["reuse"]), len(images["control"]))
            for label in ("proof", "combined"):
                self.assertLess(len(images[label]), len(images["control"]))
                self.assertLess(report[label]["success_cu"], report["control"]["success_cu"])
