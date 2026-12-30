"""Signed scalar programs with variable divisors and unchanged account reads."""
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
SHARES = """program shares
checked integers
input total:u64 members:u64 settle:u64
account report signer mut owned afterOne:u64 distributed:u64
let share:u64 = total / members
let dust:u64 = total % members
report.afterOne = total - share
report.distributed = total - dust
require settle == 1 else 771
accept
"""
CAPACITY = """program consume
checked integers
input requested:u64 settle:u64
account meter signer mut owned available:u64 used:u64
var grant:u64 = requested
if requested > meter.available
    grant = meter.available
end
meter.available = meter.available - grant
meter.used = meter.used + grant
require settle == 1 else 772
accept
"""
RELOADED = """program reloaded
checked integers
input requested:u64 clear:u64
account meter signer mut owned available:u64 used:u64
require meter.available >= requested else 773
if clear == 1
    meter.available = 0
end
meter.used = meter.available - requested
require clear == 0 else 774
accept
"""


def expr(source):
    return ast.parse(source, mode="eval").body


def words(*args):
    return pack("<" + "Q" * len(args), *args)


class Policy(unittest.TestCase):
    def test_opt_in(self):
        blob = ir.encode(CAPACITY)
        self.assertEqual(compile_program(blob), compile_program(blob, extended_bounds=False))
        for policy in (dict(extended_bounds=True),
                       dict(typed_ranges=True, relational_bounds=True, extended_bounds=True),
                       dict(typed_ranges=True, relational_bounds=True,
                            quotient_relations=True, extended_bounds=1)):
            with self.assertRaisesRegex(ValueError, "extended bounds"):
                compile_program(blob, **policy)


@unittest.skipUnless(find_spec("z3"), "requires Z3")
class Bounds(unittest.TestCase):
    def analysis(self, source=CAPACITY, **options):
        return RelationalBounds(Program(ir.encode(source)), quotient_relations=True,
                                extended_bounds=True, **options)

    def test_continuing_division_and_remainder_only(self):
        for op in ("/", "%"):
            rel = self.analysis(SHARES)
            part = expr(f"(total + 1) {op} members")
            rel.before(["let", "part", "=", part], 1)
            self.assertFalse(rel.safe(part.left))
            self.assertFalse(rel.safe(part))
            # For each operator some divisor lets part exceed total. No unproved
            # intermediate or quotient/remainder coupling is available.
            diff = expr("total - part")
            rel.before(["let", "rest", "=", diff], 2)
            self.assertFalse(rel.safe(diff))
            below = expr("(members - part) - 1")
            rel.before(["let", "bound", "=", below], 3)
            self.assertEqual(rel.safe(below), op == "%")
            rel = self.analysis(SHARES)
            rel.before(["let", "part", "=", expr(f"total {op} 0")], 1)
            self.assertFalse(rel.active)

    def test_any_store_and_join_invalidate_field(self):
        for field in ("available", "used"):
            for scoped in (False, True):
                rel = self.analysis()
                rel.before(["require", expr("meter.available >= requested")], 1)
                if scoped:
                    rel.before(["if", expr("settle == 1")], 2)
                rel.before(["meter", ".", field, "=", expr("0")], 3)
                if scoped:
                    rel.before(["end"], 4)
                diff = expr("meter.available - requested")
                rel.before(["let", "rest", "=", diff], 5)
                self.assertTrue(rel.active)
                self.assertFalse(rel.safe(diff))

    def test_unsupported_and_work_limit(self):
        for barrier in (["invoke"], ["while"], ["let", "x", "=", expr("other()")], None):
            rel = self.analysis(work_limit=1 if barrier is None else 100000)
            rel.before(["require", expr("meter.available >= requested")], 1)
            if barrier:
                rel.before(barrier, 2)
                self.assertFalse(rel.active)
            diff = expr("meter.available - requested")
            rel.before(["let", "rest", "=", diff], 3)
            self.assertFalse(rel.safe(diff))
            self.assertFalse(rel.proofs)


def shares():
    initial = [words(5, 7)]
    rng = Random(11501)
    values = [(11, 3), (0, 0), (0, 1), (1, 0), (1, MAX), (MAX, 1), (MAX, MAX),
              (MAX, MAX-1), (MAX, 2**32), (MAX, 0)]
    values.extend((rng.getrandbits(64), rng.getrandbits(64)) for _ in range(40))
    for index, (total, members) in enumerate(values):
        for settle in (0, 1):
            code = 11 if not members else 771 if not settle else None
            final = initial
            if code is None:
                # Derive both outputs from the number of complete groups.
                groups = total // members
                final = [words(total - groups, groups * members)]
            yield (f"shares-{index}-{settle}", initial, [words(total, members, settle)],
                   final, (0, code) if code else None)
    yield "late", initial, [words(11, 3, 1), words(MAX, 2, 0)], initial, (1, 771)
    yield "zero", initial, [words(11, 3, 1), words(8, 0, 0)], initial, (1, 11)
    yield "short", initial, [b""], initial, (0, 8)


def capacity():
    rng = Random(11502)
    values = [(9, 4, 2), (0, MAX, MAX), (1, MAX, 1), (MAX, 0, MAX), (MAX, 1, MAX),
              (MAX, MAX, 0), (1, 0, MAX), (8, 9, 8), (8, 9, 7), (8, 9, 9)]
    values.extend(tuple(rng.getrandbits(64) for _ in range(3)) for _ in range(40))
    for index, (available, used, requested) in enumerate(values):
        initial = [words(available, used)]
        rest = max(0, available - requested)
        total = used + available - rest
        for settle in (0, 1):
            code = 11 if total > MAX else 772 if not settle else None
            final = initial if code else [words(rest, total)]
            yield (f"capacity-{index}-{settle}", initial, [words(requested, settle)],
                   final, (0, code) if code else None)
    initial = [words(10, MAX-5)]
    yield "late", initial, [words(2, 1), words(3, 0)], initial, (1, 772)
    yield "overflow", initial, [words(2, 1), words(4, 0)], initial, (1, 11)
    yield "short", initial, [b""], initial, (0, 8)


@unittest.skipUnless(find_spec("z3") and find_spec("solders"), "requires Z3 and LiteSVM")
class SignedBounds(unittest.TestCase):
    @staticmethod
    def policies():
        from scale.matrix.unified import TRIAL
        previous = dict(TRIAL, quotient_relations=True, source_reuse=True)
        return dict(control=previous, extended=dict(previous, extended_bounds=True))

    def test_write_barrier_and_alias(self):
        from tests.test_fixed_layout import LayoutVM

        vm = LayoutVM()
        for alias in (False, True):
            source = RELOADED
            if alias:
                source = source.replace("require meter.", "account same alias meter\nrequire meter.")
            initial = [words(8, 20)] + ([words(33)] if alias else [])
            for policy in self.policies().values():
                image = compile_program(ir.encode(source), **policy)[0]
                label = "duplicate" if alias else "reload"
                # The original guard no longer protects the reloaded word.
                vm.run_case(image, (label, initial, [words(4, 1)], initial, (0, 11)))
                vm.run_case(image, (label, initial, [words(4, 0)],
                                    [words(8, 4)] + initial[1:], None))
                if alias:
                    vm.run_case(image, ("distinct", initial, [words(4, 0)], initial, (0, 2)))

    def test_signed_optimization_and_solver_replay(self):
        import z3
        from tests.test_fixed_layout import LayoutVM

        vm = LayoutVM()
        for name, source, fixtures, wrong in (
            ("shares", SHARES, shares, SHARES.replace("total - dust", "dust")),
            ("capacity", CAPACITY, capacity, CAPACITY.replace("meter.available - grant", "grant")),
        ):
            blob = ir.encode(source)
            images = {}
            cases = list(fixtures())
            self.assertEqual(len(cases), 103)
            witness = next(case for case in cases if case[0] == name + "-0-1")
            for label, options in self.policies().items():
                image = compile_program(blob, **options)[0]
                compiler = Compiler(Program(blob))
                for key, flag in options.items():
                    setattr(compiler, key, flag)
                self.assertEqual(image, compiler.build()[0])
                proofs = compiler.relational_report["proofs"]
                if label == "extended":
                    self.assertTrue(any(" - " in p["expression"] for p in proofs), proofs)
                for proof in proofs:
                    solver = z3.Solver()
                    solver.from_string(proof["smt2"])
                    self.assertEqual(solver.check(), z3.unsat)
                images[label] = image
                altered = compile_program(ir.encode(wrong), **options)[0]
                with self.assertRaisesRegex(AssertionError, witness[0]):
                    vm.run_case(altered, witness)
            report = {key: dict(elf_bytes=len(v), elf_sha256=sha256(v).hexdigest(),
                                success_cu=0, rejected_cu=0) for key, v in images.items()}
            for case in cases:
                key = "rejected_cu" if case[-1] else "success_cu"
                tx, before = vm.run_case(images["control"], case)
                changed, after = vm.run_case(images["extended"], case)
                self.assertEqual(tx, changed)
                self.assertLessEqual(after, before, case[0])
                report["control"][key] += before
                report["extended"][key] += after
            print("extended_bounds", name, len(cases), json.dumps(report, sort_keys=True), flush=True)
            self.assertLess(len(images["extended"]), len(images["control"]))
            self.assertLess(report["extended"]["success_cu"], report["control"]["success_cu"])
