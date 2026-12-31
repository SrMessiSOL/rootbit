"""Decoded forward sBPF control flow with expectations independent of lowering."""
from itertools import product
import unittest
from unittest.mock import patch

from rb.machine_ssa import analyze, before_link
from rb.sbpf import Assembler


EXIT = (0x95, 0, 0, 0)


def literal(reg, value):
    return 0xb7, reg, 0, value


def last_write(code, selector, reg):
    """Run a MOV-immediate diamond until the copy. Track the defining PC,
    even when the selected arm writes the exact same number as the entry.
    """
    registers, definitions = {3: selector}, {}
    pc = 0
    while code[pc][0] != 0xbf:
        op, dst, off, imm = code[pc]
        parent = pc
        pc += 1
        if op == 0xb7:
            registers[dst] = imm
            definitions[dst] = parent
        elif op == 5:
            pc += off
        elif op in (0x15, 0x55):
            if (registers[dst] == imm) == (op == 0x15):
                pc += off
        else:
            raise AssertionError(op)
    return parent, definitions[reg]


class MachineSSA(unittest.TestCase):
    def test_live_phi_vetoes_a_faulty_retirement(self):
        from rb.known_bits import _retire

        c = Assembler()
        c.sections, c.write_sections = [], []
        c.const(2, 7)
        c.branch("==", 3, 0, "join")
        c.const(2, 9)
        c.mark("join")
        c.store(1, 64, 2)
        original = c.insns.copy()
        graph = before_link(c)
        self.assertEqual(graph.phis[3, 2], {1: graph.writes[0][2], 2: graph.writes[2][2]})
        # Claim every definition is dead. Both incoming definitions are
        # observable through the store, so SSA must veto the proposed batch.
        with patch("rb.known_bits._live", return_value=[0] * (len(original) + 1)):
            _retire(c)
        self.assertEqual(c.insns, original)
        c.const(5, 37)
        _retire(c)
        self.assertEqual(c.insns, original)

    def test_symbolic_failure_edges_and_fallback(self):
        c = Assembler()
        c.const(3, 8)
        c.check("!=", 3, 3, 410)
        c.const(0, 9)
        g = before_link(c)
        self.assertIn(g.writes[0][3], g.used)
        self.assertNotIn(g.writes[2][0], g.used)
        c.jump("unknown")
        self.assertIsNone(before_link(c))
        c.labels["unknown"] = 0
        self.assertIsNone(before_link(c))
        c.insns.pop()
        c.emit(0x85, imm=1)
        self.assertIsNone(before_link(c))

    def test_diamond_paths(self):
        for reg, branch, left, right in product((2, 4, 9), (0x15, 0x55), (0, 1), (0, 1)):
            with self.subTest(reg=reg, branch=branch, left=left, right=right):
                code = [literal(reg, 7), (branch, 3, 2, 0),
                        literal(reg if left else 8, 7), (5, 0, 1, 0),
                        literal(reg if right else 8, 7), (0xbf, reg << 4, 0, 0), EXIT]
                seen = dict(last_write(code, value, reg) for value in (0, 1))
                g = analyze(code)
                self.assertEqual(g.parents[5], set(seen))
                self.assertNotIn((5, 8), g.phis)  # dead on both paths
                choices = {p: g.writes[pc][reg] for p, pc in seen.items()}
                self.assertTrue(set(choices.values()) <= g.used)
                if len(set(seen.values())) == 1:
                    self.assertNotIn((5, reg), g.phis)
                    self.assertEqual(g.reads[5][reg], g.writes[0][reg])
                else:
                    self.assertEqual(len(set(choices.values())), 2)
                    self.assertEqual(g.phis[5, reg], choices)
                    self.assertNotIn(g.reads[5][reg], choices.values())
                    self.assertEqual(g.origins(6), {(5, reg)})

    def test_nested_and_unrelated_comparisons(self):
        code = [literal(2, 7), (0x15, 3, 1, 0), literal(2, 8),
                (0x15, 4, 1, 0), literal(2, 9), (0xbf, 0x25, 0, 0),
                (0x15, 6, 1, 0), (0x2d, 0x57, 1, 0), literal(0, 11), EXIT]
        g = analyze(code)
        self.assertTrue(g.dominates(3, 7))
        self.assertFalse(g.dominates(4, 7))
        self.assertEqual(g.phis[3, 2], {1: g.writes[0][2], 2: g.writes[2][2]})
        self.assertEqual(g.phis[5, 2][4], g.writes[4][2])
        self.assertEqual(g.origins(6), set())
        self.assertEqual(g.origins(7), {(3, 2), (5, 2)})
        self.assertEqual(set(g.reads[7]), {5, 7})

        # A new assignment kills both joins before any use.
        killed = analyze(code[:5] + [literal(2, 0)] + code[5:])
        self.assertNotIn((3, 2), killed.phis)
        self.assertNotIn((5, 2), killed.phis)
        self.assertEqual(killed.origins(8), set())
        self.assertNotIn(killed.writes[4][2], killed.used)

    def test_wide_load_and_unreachable_slot(self):
        g = analyze([(0x15, 3, 2, 0), (0x18, 2, 0, -1), (0, 0, 0, 1),
                     (0xbf, 0x20, 0, 0), EXIT, literal(0, 5), EXIT])
        self.assertEqual(set(g.parents), {0, 1, 3, 4})
        self.assertEqual(g.parents[3], {0, 1})
        self.assertEqual(g.phis[3, 2][1], g.writes[1][2])
        self.assertNotEqual(g.phis[3, 2][0], g.writes[1][2])
        self.assertEqual(g.origins(4), {(3, 2)})

    def test_spilled_value_through_read_modify_write(self):
        g = analyze([(0x7b, 0x2a, -8, 0), (0x15, 3, 1, 0), (0x7b, 0x4a, -8, 0),
                     (0x79, 0xa5, -8, 0), (0x07, 5, 0, -1), (0x77, 5, 0, 1),
                     (0xbc, 0x55, 0, 0), (0x55, 5, 1, 0), literal(0, 11), EXIT])
        self.assertEqual(set(g.reads[0]), {2, 10})
        self.assertEqual(g.phis[3, -8], {1: g.writes[0][-8], 2: g.writes[2][-8]})
        self.assertEqual(set(g.reads[3]), {10, -8})
        for pc in (4, 5, 6, 7):
            self.assertEqual(g.reads[pc], {5: g.writes[pc - 1][5]})
        self.assertEqual(g.origins(7), {(3, -8)})

    def test_external_load_uses_address_but_produces_fresh_data(self):
        g = analyze([(0xbf, 0x12, 0, 0), (0x15, 3, 1, 0), (0xbf, 0x12, 0, 0),
                     (0x79, 0x24, 8, 0), (0x7b, 0x41, 8, 0), (0xbf, 0x40, 0, 0), EXIT])
        self.assertEqual(g.origins(3), {(3, 2)})
        self.assertEqual(set(g.reads[4]), {1, 4})
        self.assertEqual(g.reads[5][4], g.writes[3][4])
        self.assertEqual(g.origins(5), set())

    def test_unsupported_or_undefined(self):
        for prefix in (
            [(5, 0, -1, 0)], [(0x85, 0, 0, 0)], [(0xff, 0, 0, 0)],
            [(0x18, 2, 0, 3)],  # missing continuation
            [(0x15, 3, 1, 0), (0x18, 2, 0, 3), (0, 0, 0, 1)],
            [(0x63, 0x2a, -8, 0)], [(0x7b, 0x2a, -7, 0)],
            [(0xbf, 0xa2, 0, 0)],  # frame pointer escape
            [(0x15, 3, 1, 0), (0x7b, 0x2a, -8, 0), (0x79, 0xa0, -8, 0)],
        ):
            with self.subTest(code=prefix), self.assertRaises(ValueError):
                analyze(prefix + [EXIT])
