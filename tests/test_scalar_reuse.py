"""Register retention, checked reads, signed execution and error order."""
from struct import pack
import unittest
from unittest.mock import patch

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.registers import retain_reads
from rb.sbpf import FP, LOG64
from test_compact_families import LiteSVM, execute
from test_registers import assembler


SHEET = """program sheet
checked integers
input width:u64 height:u64
account out signer mut owned area:u64
require width <= 4096 else 731
require height <= 2048 else 732
out.area = width * height
accept
"""
SENSOR = """program calibration
checked integers
input gain:u64 offset:u64 raw:u64 ready:u64
account out signer mut owned reading:u64
require gain <= 64 else 733
require offset <= 256 else 734
require raw <= 65535 else 735
out.reading = raw * gain + offset
require ready == 1 else 736
accept
"""
OPTIONS = dict(compact_math=True, register_alloc=True, typed_ranges=True)


class ReadRuns(unittest.TestCase):
    def test_invalidation(self):
        for boundary in ("alias", "call", "base", "width", "changed", "label",
                         "backedge", "observer", "protected", "unknown", "live"):
            with self.subTest(boundary=boundary):
                c = assembler()
                if boundary == "label":
                    c.branch("==", 0, 0, "second")
                c.load(2, 1, 8)
                if boundary == "changed":
                    c.alu("+", 2, 1)
                c.check(">", 2, 37, 71)
                if boundary == "alias":
                    c.store(4, 8, 2)
                if boundary == "call":
                    c.syscall(LOG64)
                if boundary == "base":
                    c.mov(1, 4)
                if boundary == "unknown":
                    c.emit(0x8d)
                if boundary == "protected":
                    c.sections = [("protected", 1), ("end", 2)]
                    c.write_sections = [(0, 1)]
                if boundary in ("label", "backedge"):
                    c.mark("second")
                c.load(3, 1, 8, 4 if boundary == "width" else 8)
                c.check(">", 3, 10, 72)
                if boundary == "backedge":
                    c.branch("!=", 0, 1, "second")
                if boundary == "observer":
                    c.syscall(LOG64)
                if boundary == "live":
                    c.branch("==", 3, 0, "use")
                    c.const(3, 1)
                    c.mark("use")
                    c.store(4, 0, 3)
                before = c.insns.copy()
                retain_reads(c)
                self.assertEqual(c.insns, before)

    def test_overlapping_value_cannot_be_updated(self):
        c = assembler()
        c.load(2, 1, 8)
        c.load(3, 1, 8)
        c.alu("+", 3, 7)
        c.store(4, 0, 2)
        c.store(4, 8, 3)
        before = c.insns.copy()
        retain_reads(c)
        self.assertEqual(c.insns, before)

    def test_dominating_read_survives_conditional_frame_store(self):
        c = assembler()
        c.load(2, 1, 8)
        c.branch("==", 2, 0, "use")
        c.store(FP, -8, 3)
        c.mark("use")
        c.load(3, 1, 8)
        c.alu("+", 3, 2)
        c.store(4, 8, 3)
        retain_reads(c)
        self.assertEqual(len(c.insns), 5)
        reg = c.insns[0][1]
        self.assertEqual([c.insns[i][1] for i in (1, 3)], [reg, reg])
        self.assertEqual(c.insns[4][2], reg)
        self.assertEqual(c.labels["use"], 3)


@unittest.skipIf(LiteSVM is None, "solders required")
class SignedReads(unittest.TestCase):
    def test_signed_results_and_late_rollback(self):
        for source, cases in (
            (SHEET, [((4096, 2048), 4096 * 2048, None), ((4097, 2049), None, 731),
                     ((0, 2049), None, 732)]),
            (SENSOR, [((7, 19, 213, 1), 1510, None), ((65, 257, 65536, 0), None, 733),
                      ((64, 257, 65536, 0), None, 734), ((64, 256, 65536, 0), None, 735),
                      ((64, 256, 65535, 0), None, 736)]),
        ):
            blob = ir.encode(source)
            routes = [(1, source.replace("input ", "input tag:u8 "))]
            with patch("rb.registers.retain_reads"):
                baseline = compile_program(blob, **OPTIONS)[0]
                shared = bundle(routes, outline=True, **OPTIONS)
            self.assertEqual(bundle(routes, outline=True, **OPTIONS), shared)
            optimized = compile_program(blob, **OPTIONS)[0]
            self.assertLess(len(optimized), len(baseline))
            for words, expected, error in cases:
                msg = pack(f"<{len(words)}Q", *words)
                initial = b"Q" * 8
                a, b = (execute(image, msg, initial) for image in (baseline, optimized))
                self.assertEqual(a[0], b[0])
                self.assertLessEqual(b[1], a[1])
                if error is not None:
                    self.assertIn(f"Custom({error})", b[0][0])
                    self.assertEqual(b[0][1], initial)
                else:
                    self.assertEqual(b[0][:2], (None, pack("<Q", expected)))
                    self.assertLess(b[1], a[1])
