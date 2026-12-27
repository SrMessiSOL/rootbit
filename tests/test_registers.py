"""Machine-level allocation, alias boundaries and linked frame regressions."""
from importlib.util import find_spec
from struct import pack
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.outline import share_regions
from rb.registers import allocate, liveness, word
from rb.sbpf import Assembler, FP, elf
from test_compact_families import SENSOR, wire
from test_outline import LiteSVM, frame_probe, run


def assembler():
    c = Assembler()
    c.sections, c.write_sections = [], []
    c.ratios, c.verify_all = set(), False
    c.reserve(16)
    return c


class Allocation(unittest.TestCase):
    def test_policy_and_fallback(self):
        blob = ir.encode(SENSOR)
        with self.assertRaisesRegex(ValueError, "register policy"):
            compile_program(blob, register_alloc=1)
        with self.assertRaisesRegex(ValueError, "register policy"):
            bundle([(1, SENSOR)], register_alloc="yes")
        self.assertEqual(compile_program(blob, False), compile_program(blob, False, register_alloc=True))
        c = assembler()
        c.store(FP, -8, 2)
        c.emit(0x8d)  # unfamiliar control transfer
        self.assertIsNone(liveness(c))
        original = c.insns.copy()
        allocate(c)
        self.assertEqual(c.insns, original)

    def test_promote_and_keep_other_live_registers(self):
        for live in (False, True):
            c = assembler()
            c.const(2, 11)
            c.store(FP, -8, 2)
            if live:
                c.check("==", 2, 0, 31)
            c.const(2, 51)
            c.load(3, FP, -8)
            c.check("==", 3, 2, 32, reg=True)
            c.store(FP, -16, 2)  # dead
            allocate(c)
            self.assertEqual(len(c.insns), 5 if live else 3)
            self.assertFalse(any(i[0] in (0x79, 0x7b) for i in c.insns))
            self.assertEqual(c.insns[0][1], 2 if live else 3)

    def test_observable_frame_and_control_boundaries(self):
        for reason in ("read", "syscall", "alias", "join", "overwrite", "narrow", "protected"):
            with self.subTest(reason=reason):
                c = assembler()
                c.const(2, 1)
                if reason == "join":
                    c.branch("==", 2, 1, "later")
                c.store(FP, -8, 2)
                if reason == "read":
                    c.load(5, FP, -8)
                if reason == "syscall":
                    c.emit(0x85)
                if reason == "alias":
                    c.pointer(4, FP, -8)
                    c.load(5, 4)
                if reason == "join":
                    c.mark("later")
                if reason == "overwrite":
                    c.const(3, 17)
                if reason == "narrow":
                    c.store(FP, -7, 4, 1)
                c.load(3, FP, -8)
                if reason == "protected":
                    c.sections = [("start", 0), ("end", len(c.insns))]
                    c.write_sections = [(0, 1)]
                original = c.insns.copy()
                allocate(c)
                self.assertEqual(c.insns, original)

    def test_loop_carried_value_and_latch(self):
        c = assembler()
        c.store(FP, -16, 2)
        c.mark("again")
        c.load(3, FP, -8)
        c.alu("+", 3, 1)
        c.store(FP, -8, 3)
        c.repeat_bounds[len(c.insns)] = 4
        c.branch("<", 3, 5, "again")
        self.assertTrue(liveness(c)[-2] & word(-8))
        allocate(c)
        self.assertEqual(c.labels, {"again": 0})
        self.assertEqual(c.repeat_bounds, {3: 4})
        self.assertEqual(c.insns[2][0], 0x7b)

    @unittest.skipUnless(find_spec("z3"), "Z3 required")
    def test_machine_writes_in_exact_link(self):
        from tools.check_bundle import check_bundle
        routes = [(1, SENSOR)]
        opts = dict(**wire(SENSOR), register_alloc=True, compact_math=True,
                    long_dispatch=True, outline=True, repeats=True, match_by_content=True)
        image = bundle(routes, **opts)
        checked = check_bundle(routes, image, **opts)
        self.assertEqual(len(checked["handlers"][0]["sites"]), 1)
        with self.assertRaises(ValueError):
            check_bundle(routes, image[:-1] + bytes([image[-1] ^ 1]), **opts)

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_shared_loop_with_live_callers(self):
        for failure in (False, True):
            probes = [frame_probe(gap, failure) for gap in (8, 72)]
            bodies = {i: raw for i, (_, raw) in enumerate(probes)}
            for c, _ in probes:
                c.register_alloc = True
            tail = share_regions({i: c for i, (c, _) in enumerate(probes)}, bodies)
            self.assertTrue(tail)
            for i, (_, raw) in enumerate(probes):
                jump = pack("<BBhi", 5, 0, len(bodies[0]) // 8 if i else 0, 0)
                assembled = elf(jump + b"".join(bodies.values()) + tail)
                self.assertEqual(run(elf(raw))[0], run(assembled)[0])

    @unittest.skipIf(LiteSVM is None, "solders required")
    def test_different_outputs_from_the_same_helper(self):
        by_caller = {}
        for consumer in (2, 3):
            c = assembler()
            c.register_alloc = True
            c.const(2, 4)
            c.const(3, 7)
            for n in range(140):
                c.alu("+", 2 + n % 2, 1)
            c.check("!=", consumer, 74 if consumer == 2 else 77, 81)
            by_caller[consumer] = c
        bodies = {k: c.link()[0] for k, c in by_caller.items()}
        tail = share_regions(by_caller, bodies)
        self.assertTrue(tail)
        for i in range(2):
            jump = pack("<BBhi", 5, 0, i * (len(bodies[2]) // 8), 0)
            self.assertIsNone(run(elf(jump + b"".join(bodies.values()) + tail))[0][0])
