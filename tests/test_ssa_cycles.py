"""Independent controls for machine SSA latches and scalar call summaries."""
from struct import iter_unpack, pack
import unittest

from rb import build_profile
from rb.known_bits import simplify
from rb.machine_ssa import OutsideSubset, analyze, before_link
from rb.machine_ssa_ranges import MAX, TOP, intervals, linked_intervals
from rb.sbpf import ALU, Assembler, elf
from tests.test_compact_families import LiteSVM, execute


EXIT = (0x95, 0, 0, 0)


def kernel(op, operand, *, high=False, later=False, store=False):
    """One low byte, three steps. Extra writes deliberately break a bound."""
    c = Assembler()
    c.sections, c.write_sections = [], []
    c.verify_all = c.outlining = c.store_bounds = c.fixed_store_checks = False
    c.load(2, 1, 96, 8 if high else 1)
    c.const(3, 0)
    c.mark("loop")
    c.alu("+", 3, 1)
    c.alu(op, 2, operand)
    if later:
        c.branch("!=", 3, 1, "latch")
        c.const(2, 1025)
    if store:
        c.store(1, 96, 2)
    c.mark("latch")
    c.repeat_bounds[len(c.insns)] = 2
    c.branch("<", 3, 3, "loop")
    c.store(1, 96, 2)
    return c


class CycleFacts(unittest.TestCase):
    def test_loop_versions_and_declared_edges(self):
        c = kernel("%", 257)
        code, graph = before_link(c, with_code=True)
        self.assertEqual(graph.phis[2, 2], {1: graph.writes[0][2], 4: graph.writes[3][2]})
        self.assertTrue(graph.dominates(2, 4))
        self.assertIn((2, 2), graph.origins(3))
        self.assertEqual(intervals(code, graph)[3][2], (0, 255))
        with self.assertRaises(OutsideSubset):
            analyze(code)
        with self.assertRaises(OutsideSubset):
            analyze(code, latches={4: 0})
        # Entry can skip the header at PC 1, so the backedge is irreducible.
        with self.assertRaisesRegex(OutsideSubset, "irreducible"):
            analyze([(0x15, 2, 1, 0), (0xb7, 3, 0, 1), (0xa5, 2, -2, 1), EXIT],
                    latches={2: 3})

    def test_only_stable_bounds_erase_an_identity(self):
        for op, imm in (("&", 255), ("%", 257)):
            for variant in ({}, {"high": True}, {"later": True}, {"store": True}):
                with self.subTest(op=op, variant=variant):
                    c = kernel(op, imm, **variant)
                    before = c.insns.copy()
                    simplify(c)
                    self.assertEqual(c.insns, before if variant else before[:3] + before[4:])
                    self.assertEqual(set(c.repeat_bounds), {len(c.insns) - 2})
        for op, imm in (("&", 254), ("%", 0), ("%", 255)):
            c = kernel(op, imm)
            before = c.insns.copy()
            simplify(c)
            self.assertEqual(c.insns, before)

    def test_loop_cannot_use_intermediate_range_or_small_trip_hint(self):
        # The increasing counter has no stable small upper bound in this
        # abstraction. A bound annotation must never truncate dataflow.
        c = kernel("&", 255)
        c.insns[3] = (ALU["+"], 2, 0, 0, 1, "add")
        c.repeat_bounds[4] = 1
        code, graph = before_link(c, with_code=True)
        self.assertEqual(intervals(code, graph)[3][2], TOP)

    def test_nested_callee_and_caller_saved_versions(self):
        code = [(0xb7, 2, 0, 5), (0x85, 0x10, 0, 2), (0xbf, 0x20, 0, 0), EXIT,
                (0x85, 0x10, 0, 2), (0x07, 2, 0, 1), EXIT,
                (0x57, 2, 0, 15), (0xb7, 0, 0, 0), EXIT]
        graphs, uses, summaries = linked_intervals(code)
        self.assertEqual(set(graphs), {0, 4, 7})
        self.assertEqual(summaries[7][2], (0, 15))
        self.assertEqual(summaries[4][2], (1, 16))
        self.assertEqual(uses[2][2], (1, 16))
        self.assertEqual(graphs[0].reads[2][2], graphs[0].writes[1][2])
        self.assertEqual(set(graphs[0].writes[1]), set(range(6)))
        # Recompute with a changed body at that same target.
        code[7] = (0xbf, 0x32, 0, 0)
        self.assertEqual(linked_intervals(code)[1][2][2], TOP)

    def test_errors_join_and_unsupported_calls_fail_closed(self):
        caller = [(0x85, 0x10, 0, 1), EXIT]
        code = caller + [(0x15, 4, 2, 0), (0xb7, 2, 0, 9), EXIT, (0xb7, 0, 0, 11), EXIT]
        # One return leaves the argument unconstrained.
        self.assertEqual(linked_intervals(code)[2][2][2], TOP)
        for invalid in ([(0x85, 0, 0, 1), EXIT], caller + [(0x85, 0x10, 0, -1), EXIT],
                        caller + [(0x7b, 0x21, 0, 0), EXIT],
                        [(0x85, 0x10, 0, 1), (5, 0, 0, 0), EXIT],
                        [(0x85, 0x10, 0, 1), EXIT] * 9 + [EXIT]):
            with self.assertRaises(OutsideSubset):
                linked_intervals(invalid)


@unittest.skipIf(LiteSVM is None, "requires solders")
class SignedCycles(unittest.TestCase):
    def test_replay_identity_and_later_change(self):
        for op, imm in (("&", 255), ("%", 257)):
            for later in (False, True):
                baseline = kernel(op, imm, later=later)
                c = kernel(op, imm, later=later)
                simplify(c)
                original, image = elf(baseline.link()[0]), elf(c.link()[0])
                self.assertEqual(len(original) - len(image), 0 if later else 8)
                for seed in (0, 1, 254, 255, MAX):
                    x = seed & 255
                    for iteration in range(3):
                        x = x & imm if op == "&" else x % imm
                        if later and not iteration:
                            x = 1025
                    initial = pack("<Q", seed)
                    before, old_cu = execute(original, b"", initial)
                    after, cu = execute(image, b"", initial)
                    self.assertEqual(before, after)
                    self.assertEqual(after[:3], (None, pack("<Q", x), 10000))
                    self.assertLessEqual(cu, old_cu)
                    print("SSA", op, imm, later, seed, "bytes", len(original), len(image),
                          "CU", old_cu, cu)

    def test_checked_profile_variable_trip_count(self):
        from tests.test_certify_loops import COUNT

        _, compiler = build_profile.prepare(COUNT, {})
        image = compiler.build()[0]
        code = list(iter_unpack("<BBhi", image[120:]))
        self.assertTrue(compiler.repeat_bounds)
        graphs, _, _ = linked_intervals(code, latches=compiler.repeat_bounds)
        self.assertTrue(any(p >= pc for pc, edges in graphs[0].parents.items() for p in edges))
        for initial, n, failure in ((9, 0, None), (9, 4, None), (9, 5, 13), (MAX - 1, 2, 11)):
            state = pack("<Q", initial)
            result, _ = execute(image, pack("<Q", n), state)
            if failure is None:
                self.assertEqual(result[:2], (None, pack("<Q", initial + n)))
            else:
                self.assertIn(f"Custom({failure})", result[0])
                self.assertEqual(result[1], state)

    def test_checked_profile_nested_functions(self):
        from tests.test_certify_calls import REGISTER

        _, compiler = build_profile.prepare(REGISTER, {})
        image = compiler.build()[0]
        graphs, _, _ = linked_intervals(list(iter_unpack("<BBhi", image[120:])))
        self.assertGreaterEqual(len(graphs), 3)
        initial = pack("<QQ", 13, 27)
        for first, second in ((0, 0), (MAX - 2, MAX - 1), (MAX - 1, 1), (1, MAX)):
            result, _ = execute(image, pack("<QQ", first, second), initial)
            if first + 2 > MAX or second + 1 > MAX:
                self.assertIn("Custom(11)", result[0])
                self.assertEqual(result[1], initial)
            else:
                self.assertEqual(result[:2], (None, pack("<QQ", first + 2, second + 1)))
            self.assertEqual(result[2], 10000)
