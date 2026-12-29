"""Distinguish an ELF postcondition, an entire operation and a measured example."""
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
from struct import pack
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from rb.checks.promises import certify
from test_compact_families import execute, LiteSVM


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "scale/promises"


@unittest.skipUnless(find_spec("z3"), "requires z3-solver")
class Promises(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.tmp = Path(work.name)
        self.path = self.tmp / "decision.promise"
        self.source = self.tmp / "decision.root"
        self.original = (DATA / self.path.name).read_text()
        self.path.write_text(self.original)
        shutil.copyfile(DATA / self.source.name, self.source)

    def cli(self, *args, expected="proved"):
        child = subprocess.run([sys.executable, "-B", ROOT / "rootbit.py", "certify", self.path, *args],
                               cwd=self.tmp, text=True, capture_output=True)
        self.assertEqual(child.returncode, int(expected != "proved"), child.stderr + child.stdout)
        report = json.loads(child.stdout)
        self.assertEqual(report["status"], expected)
        return report

    def test_only_the_proved_image_is_emitted(self):
        out = self.tmp / "vote.so"
        report = self.cli("-o", out)
        self.assertEqual(report["claims"], dict.fromkeys(("OnlyIf", "Works", "Effect"), "proved"))
        self.assertEqual(report["elf_sha256"], sha256(out.read_bytes()).hexdigest())
        self.assertEqual(report, self.cli("--against", out))
        small = self.cli("--compact")
        self.assertTrue(small["profile"]["compact_predicates"])
        self.assertEqual(small["claims"], report["claims"])
        self.assertNotEqual(small["elf_sha256"], report["elf_sha256"])
        self.cli("--compact", "--against", out, expected="inconclusive")
        self.cli("-o", out, expected="inconclusive")
        out.write_bytes(out.read_bytes()[:-1]+b"\xff")
        self.cli("--against", out, expected="inconclusive")
        self.source.write_text(self.source.read_text().replace("yes > state.deny", "yes >= state.deny"))
        refused = self.tmp / "changed.so"
        result = self.cli("-o", refused, expected="refuted")
        self.assertEqual(result["claims"], dict(OnlyIf="proved", Works="proved", Effect="refuted"))
        case = result["counterexamples"]["Effect"]
        self.assertEqual(case["initial"]["state.yes"], case["initial"]["state.deny"])
        self.assertFalse(refused.exists())

    def test_both_acceptance_directions_and_no_vacuity(self):
        for old, new, claim in (("status == 0", "status <= 1", "Works"),
                                ("revision < 18446744073709551615", "revision < 10", "OnlyIf")):
            self.path.write_text(self.original.replace(old, new))
            _, report = certify(self.path)
            self.assertEqual(report["status"], "refuted")
            self.assertEqual(list(report["counterexamples"]), [claim])
        for old, new in (("status == 0", "status > 255"), ("status == 0", "status // 0 == 0"),
                         ("revision + 1", "revision - 1"), ("yes:u64 deny:u64", "deny:u64 yes:u64"),
                         ("signer mut", "mut"), ("required:u64", "required:u8"),
                         ("keep state.yes", "keep"), ("keep ", "keep state.required "),
                         ("revision + 1", "abs(revision)"), ("revision + 1", "state.unknown"),
                         ("revision + 1", "revision > 1"), ("allow", "when")):
            with self.subTest(new=new), self.assertRaises(ValueError):
                self.path.write_text(self.original.replace(old, new))
                certify(self.path)

    def test_unknown_is_not_a_proof(self):
        import z3
        with patch("z3.SolverFor") as make:
            make.return_value.check.return_value = z3.unknown
            with self.assertRaisesRegex(ValueError, "inconclusive"):
                certify(self.path)

    def test_subtraction_checks_every_bit_before_projecting_the_result(self):
        import z3 as z
        from rb.checks.promise_spec import expression
        a, b, c = z.BitVecs("cap offset count", 64)
        result, defined = expression("cap - (offset + count)", dict(cap=a, offset=b, count=c))
        self.assertEqual(result.size(), 64)
        cap, total = z.ZeroExt(1, a), z.ZeroExt(1, b) + z.ZeroExt(1, c)
        solver = z.Solver()
        solver.set(timeout=5000)
        solver.add(defined != z.UGE(cap, total))
        self.assertEqual(solver.check(), z.unsat)
        # A full-width sum of 2**64 cannot be treated as zero.
        solver.reset()
        solver.add(defined, b == 2**64-1, c == 1)
        self.assertEqual(solver.check(), z.unsat)
        sample = {"cap": z.BitVecVal(8, 64), "offset": z.BitVecVal(3, 64),
                  "count": z.BitVecVal(1, 64)}
        amount, valid = expression("cap - (offset + count)", sample)
        self.assertTrue(z.is_true(z.simplify(valid)))
        self.assertEqual(z.simplify(amount).as_long(), 4)
        for compact in (False, True):
            _, proof = certify(DATA / "range_quote.promise", compact=compact)
            self.assertEqual(proof["status"], "proved")

    def test_missing_privileges_are_not_assumed(self):
        from rb import ir
        from rb.checks.promises import PROFILE, establish
        from rb.checks.promise_spec import parse
        from rb.compiler import compile_program
        from rb.language import Program
        source = self.source.read_text()
        statements = parse(self.path.read_bytes())[2]
        declared = Program(ir.encode(source))
        # Feed the interpreter a separately compiled program without a signer
        # gate. Public certification also checks the ABI and byte equality.
        changed = ir.encode(source.replace("signer mut owned", "mut owned"))
        result = establish(declared, compile_program(changed, **PROFILE)[0], statements)
        self.assertEqual(result["claims"]["OnlyIf"], "refuted")
        self.assertFalse(result["counterexamples"]["OnlyIf"]["permissions"]["signer"])

    def test_floor_zero_branch_is_exact_only_on_defined_division(self):
        import z3 as z
        from rb.checks.promise_vm import branch_condition, BRANCH
        x, d, q, r = z.Ints("dividend divisor quotient remainder")
        solver = z.Solver()
        solver.set(timeout=5000)
        solver.add(x >= 0, q >= 0, d > 0, r >= 0, r < d, x == q*d+r, (q == 0) != (x < d))
        self.assertEqual(solver.check(), z.unsat)
        # Cross-check every unsigned jump against bit-vector division.
        a, b = z.BitVecs("a b", 8)
        value = z.UDiv(a, b)
        for op, compare in BRANCH.items():
            for rhs in (z.BitVecVal(0, 8), z.BitVecVal(1, 8)):
                solver = z.SolverFor("QF_BV")
                solver.add(b != 0, branch_condition(op, value, rhs) != compare(value, rhs))
                self.assertEqual(solver.check(), z.unsat)
        _, proof = certify(DATA / "retry_log.promise")
        self.assertEqual(proof["status"], "proved")

    def test_visits_and_traps(self):
        import z3 as z
        from rb.checks import promise_vm
        from rb.checks.promises import establish
        from rb.checks.promise_spec import parse
        from rb.language import Program
        from rb import ir
        with self.assertRaisesRegex(ValueError, "forward"):
            list(promise_vm.execute([(5, 0, -1, 0)], {}, {}))
        p = Program(ir.encode(self.source.read_text()))
        b, _ = certify(self.path)
        paths = [(z.BoolVal(False), z.BitVecVal(1, 64), {})]
        with patch.object(promise_vm, "execute", return_value=paths):
            with self.assertRaisesRegex(ValueError, "trap"):
                establish(p, b, parse(self.path.read_bytes())[2])

    def test_partial_claim_requires_a_successful_example(self):
        contract = self.tmp / "burn.property"
        text = (DATA / "burn.property").read_text()
        text = text.replace("../matrix/medium", (ROOT / "scale/matrix/medium").as_posix())
        for invalid in (text.replace("qty=10", "qty=9"), text.replace("state.held=10", "state.held=0"),
                        text.replace("decimals=6", "decimals=999"), text.replace("when", "allow"),
                        text.replace("mint=1", "mint=1 mint=1")):
            with self.assertRaises(ValueError):
                contract.write_text(invalid)
                certify(contract)

    @unittest.skipUnless(LiteSVM, "requires solders")
    def test_exact_matrix_governance_image_and_tie(self):
        contract = self.tmp / "governance.property"
        contract.write_text((DATA / contract.name).read_text().replace("../matrix/advanced/", ""))
        source = self.tmp / "governance.root"
        text = (ROOT / "scale/matrix/advanced/governance.root").read_text()
        initial = pack("<5QBBQ", 8, 50, 100, 50, 50, 40, 0, 0)
        txs = []
        for op, result, status in ((">", "proved", 2), (">=", "refuted", 1)):
            source.write_text(text.replace("state.yes > state.deny", f"state.yes {op} state.deny"))
            image, report = certify(contract)
            self.assertEqual(report["claims"], {"ConditionalEffect": result})
            (err, data, _, signed), _ = execute(image, pack("<QQ", 51, 8), initial)
            self.assertIsNone(err)
            self.assertEqual(data, pack("<5QBBQ", 9, 50, 100, 50, 50, 40, status, 40))
            txs.append(signed)
        self.assertEqual(*txs)
