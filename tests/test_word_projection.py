"""Only the in-place, zero-extending MOV32 encoding is used for a low word."""
from importlib.util import find_spec
from struct import pack
from types import SimpleNamespace
import unittest

from rb.checks.check_numeric import preserve_bases
from rb.dev import simulate
from rb.sbpf import elf


LOW = (0xbc, 0, 0, 0)
BAD = [(0xbc, 0x20, 0, 0), (0xbc, 0, 1, 0), (0xbc, 0, 0, 1), (0xbc, 0xaa, 0, 0)]
EXIT = (0x95, 0, 0, 0)


class WordProjection(unittest.TestCase):
    def test_concrete_high_bit(self):
        program = SimpleNamespace(pdas=(), body=(), accounts={}, inputs={}, input_size=0)
        compiler = SimpleNamespace(p=program, sections=[("entry", 0)])

        def run(projection):
            code = [(0xb7, 0, 0, -1), projection, EXIT]
            image = elf(b"".join(pack("<BBhi", *ins) for ins in code))
            return simulate(compiler, image, {"status": 0xffffffff})

        self.assertEqual(run(LOW)["status"], 0xffffffff)
        for bad in BAD:
            with self.assertRaisesRegex(ValueError, "invalid self MOV32"):
                run(bad)

    def test_numeric_base_protection(self):
        program = SimpleNamespace(accounts={"state": SimpleNamespace(reg=6)})

        def walk(projection):
            op, pair, off, imm = projection
            code = [(op, pair & 15, pair >> 4, off, imm), (0x79, 2, 4, 88, 0)]
            preserve_bases(program, code, {}, 0, 2, [dict(pc=1, kind="read")], set())

        walk(LOW)
        for bad in BAD + [(0xbc, 0x66, 0, 0)]:
            with self.assertRaisesRegex(ValueError, "numeric (base|predecessor)"):
                walk(bad)

    @unittest.skipUnless(find_spec("z3"), "requires Z3")
    def test_symbolic_remainder(self):
        import z3 as z
        from rb import branches
        from rb.checks import promise_vm

        x = z.BitVec("projection_input", 64)
        memory = {(1, 0, 8): x}
        load = (0x79, 0x10, 0, 0)
        code = [load, LOW, EXIT]
        (result, guard), = branches.execute(code, memory, {}, statuses=True)
        (allowed, value, _), = promise_vm.execute(code, memory, {})
        expected = z.URem(x, 1 << 32)
        solver = z.Solver()
        solver.add(z.Or(z.Not(guard), z.Not(allowed), result != expected, value != expected))
        self.assertEqual(solver.check(), z.unsat)
        for bad in BAD + [(0xbc, 0x11, 0, 0)]:
            code = [load, bad, EXIT]
            with self.assertRaises(ValueError):
                list(branches.execute(code, memory, {}, statuses=True))
            with self.assertRaises(ValueError):
                list(promise_vm.execute(code, memory, {}))
