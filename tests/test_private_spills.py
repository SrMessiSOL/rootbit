"""Proven frame independence and conservative handling of unmarked code."""
from struct import pack
import unittest

from rb import ir
from rb.checks.check_bundle import check_bundle
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.registers import retain_reads, retire_private
from rb.sbpf import FP, LOG64
from test_checked_spills import CONVERSION, OPTS
from test_compact_families import execute, LiteSVM, word
from test_registers import assembler


ENVELOPE = """program envelope
checked integers
input tag:u8 pos:u64 gain:u64
account sample signer mut owned prefix score:u64
let first:u64 = load64(sample, pos)
let next:u64 = load64(sample, pos+8)
let sum:u64 = first * gain + next * gain
sample.score = sum
require sum >= 3 else 713
accept
"""


class PrivateSpills(unittest.TestCase):
    def test_opt_in(self):
        for opts in (dict(private_spills=True), dict(**OPTS, private_spills=1)):
            with self.assertRaisesRegex(ValueError, "private spills"):
                compile_program(ir.encode(CONVERSION), **opts)
            with self.assertRaisesRegex(ValueError, "private spills"):
                bundle([(3, ENVELOPE)], **opts)
        with self.assertRaisesRegex(ValueError, "private spills"):
            bundle([(3, ENVELOPE)], **OPTS, outline=True, private_spills=True)
        self.assertEqual(compile_program(ir.encode(CONVERSION), **OPTS),
                         compile_program(ir.encode(CONVERSION), **OPTS, private_spills=False))

    def test_emission_identity_and_observers(self):
        for mode in ("intact", "replaced", "call", "observer", "protected", "unmarked", "branch"):
            with self.subTest(mode=mode):
                c = assembler()
                c.private_spills = True
                c.store(FP, -8, 3)
                c.load(2, 5, 88)
                read = c.insns[-1]
                c.input_loads = {id(read): read} if mode != "unmarked" else {}
                if mode == "replaced":
                    c.insns[-1] = tuple(list(read))
                if mode == "protected":
                    c.sections = [("start", 0), ("end", 1)]
                    c.write_sections = [(0, 1)]
                if mode == "observer":
                    c.load(4, FP, -8)
                if mode == "call":
                    c.syscall(LOG64)
                if mode == "branch":
                    c.branch("==", 2, 0, "other")
                    c.store(FP, -8, 2)
                    c.mark("other")
                    c.load(4, FP, -8)
                before = c.insns.copy()
                retire_private(c)
                self.assertEqual(c.insns, before[1:] if mode == "intact" else before)

    def test_disjoint_frame_words(self):
        for mode in ("plain", "alias", "partial", "indirect", "call", "protected", "entry", "pointer"):
            with self.subTest(mode=mode):
                c = assembler()
                c.private_spills, c.input_loads = True, {}
                if mode == "entry":
                    c.branch("==", 0, 5, "other")
                for i in range(2):
                    if i:
                        if mode == "entry":
                            c.mark("other")
                        if mode == "call":
                            c.syscall(LOG64)
                        c.store(3 if mode == "indirect" else FP,
                                -8 if mode == "alias" else -16, 6, 1 if mode == "partial" else 8)
                    c.load(2, FP, -8)
                    if mode == "pointer":
                        c.load(3, 2, 8)
                    else:
                        c.check(">", 2, 9, 17)
                if mode == "protected":
                    c.sections = [("start", 0), ("end", 1)]
                    c.write_sections = [(0, 1)]
                before = c.insns.copy()
                retain_reads(c)
                if mode == "plain":
                    self.assertEqual(len(c.insns), len(before)-1)
                    self.assertEqual(c.insns[0][1], c.insns[-1][1])
                else:
                    self.assertEqual(c.insns, before)

    def test_value_needed_on_another_edge(self):
        for observe in (False, True):
            c = assembler()
            c.private_spills, c.input_loads = True, {}
            c.load(2, FP, -8)
            c.branch("==", 2, 0, "join")
            c.store(FP, -16, 6)
            c.mark("join")
            if observe:
                c.check(">", 2, 7, 21)
            c.load(2, FP, -8)
            c.check(">", 2, 9, 17)
            before = c.insns.copy()
            retain_reads(c)
            self.assertEqual(c.insns, before)


@unittest.skipIf(LiteSVM is None, "solders required")
class Replay(unittest.TestCase):
    def compare(self, pair, msg, initial, expected):
        a, b = [execute(img, msg, initial) for img in pair]
        self.assertEqual(a[0], b[0])
        if expected is None:
            self.assertIsNotNone(b[0][0])
            self.assertEqual(b[0][1], initial)
        else:
            self.assertEqual(b[0][:2], (None, expected))
        self.assertLessEqual(b[1], a[1])
        return a[1] - b[1]

    def test_two_dynamic_inputs_and_rollback(self):
        pair = []
        for private in (False, True):
            flags = dict(**OPTS, decode_first=True, private_spills=private)
            routes = [(3, ENVELOPE)]
            image = bundle(routes, **flags)
            handler, = check_bundle(routes, image, reads=True, direct_fields=True, **flags)["handlers"]
            self.assertEqual(len(handler["scalar_reads"]), 2)
            self.assertEqual(len(handler["direct_fields"]), 1)
            pair.append(image)
        self.assertLess(len(pair[1]), len(pair[0]))
        for pos, gain, value in ((8, 4, 20), (0, 2, 18), (16, 4, None), (8, 0, None),
                                 (8, 1 << 63, None), (2**64-1, 1, None)):
            saved = self.compare(pair, pack("<BQQ", 3, pos, gain), pack("<3Q", 7, 2, 3),
                                 None if value is None else pack("<3Q", value, 2, 3))
            if value is not None:
                self.assertGreater(saved, 0)

    def test_wide_division_and_late_failure(self):
        pair = [compile_program(ir.encode(CONVERSION), private_spills=use, **OPTS)[0]
                for use in (False, True)]
        self.assertLess(len(pair[1]), len(pair[0]))
        saved = 0
        for x in (0, 2, 3, 2**64-1, 2**64, 2**128-1):
            for y in (0, 1):
                saved += self.compare(pair, word(x) + word(y, 64), b"Q" * 16,
                                      word(x // 3) if y else None)
        self.assertGreater(saved, 0)
