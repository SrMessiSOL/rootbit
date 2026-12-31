"""Return intervals transported through private spills, copied words and joins."""
from hashlib import sha256
from struct import pack
import unittest
from unittest.mock import patch

from rb.machine_ssa_ranges import MAX, linked_intervals
from rb.machine_ssa_returns import simplify_returns
from rb.sbpf import ALU, FP, JUMPS, Assembler
from tests.test_compact_families import LiteSVM, execute
from tests.test_ssa_returns import build, words


TIMETABLE = """program service_schedule
checked integers
input minute:u64 route:u8 permit:u8
account schedule signer mut owned next_minute:u64 slot:u64 trips:u64
native fn daily(t:u64) -> u64 = t % 1440
native fn regular(t:u64) -> u64 = daily(t) / 15
native fn reduced(t:u64) -> u64 = daily(t) / 30
native fn weekly(t:u64) -> u64 = t % 10080
native fn weekday(t:u64) -> u64 = weekly(t) / 1440
require route <= 1 else 751
require minute >= schedule.next_minute else 752
let day:u64 = weekday(minute)
var interval:u64 = 0
if route == 0
    interval = regular(minute)
else
    interval = reduced(minute)
end
let index:u64 = (day % 7) * 96 + (interval % 96)
schedule.slot = index
schedule.next_minute = minute + 1
schedule.trips = schedule.trips + 1
require permit == 1 else 753
accept
"""

SENSOR = """program calibrated_samples
checked integers
input packet:u64 permit:u8
account meter signer mut owned channel:u64 bias:u64 ceiling:u64 total:u64 count:u64 last:u64
native fn high_byte(x:u64) -> u64 = x / 72057594037927936
native fn source(x:u64) -> u64 = high_byte(x) / 4
native fn payload(x:u64) -> u64 = x % 4096
native fn reading(x:u64) -> u64 = payload(x) / 4
let value:u64 = reading(packet)
let sender:u64 = source(packet)
require sender == meter.channel else 761
let calibrated:u64 = (value % 1024) + meter.bias
require calibrated <= meter.ceiling else 762
meter.last = calibrated
meter.total = meter.total + calibrated
meter.count = meter.count + 1
require permit == 1 else 763
accept
"""


def direct_results(code, graph):
    """Previous eligibility rule. Use exactly the same front end and linker."""
    return {writes[2] for pc, writes in graph.writes.items() if code[pc][0] == 0x85}


def images(src):
    with patch("rb.machine_ssa_returns._return_versions", direct_results):
        _, old = build(src)
    return old, build(src)[1]


def copied(mode):
    c = Assembler()
    c.optimize = c.typed_integers = True
    c.verify_all = c.outlining = c.store_bounds = c.fixed_store_checks = False
    c.write_sections, c.expired_loop_slots = [], {}
    name = "__rbi_leaf_value"
    c.sections = [("entry", 0)]
    c.leaves = {name: [0]}
    c.emit(0x85, src=1)
    c.mov(4, 2)
    c.store(FP, -8, 4)
    c.const(6, 0)
    c.mark("head")
    c.load(5, FP, -8)
    c.alu("&", 5, 255)
    if mode in ("indirect", "restore"):
        c.store(1, 96, 5)
    if mode == "unrelated":
        c.const(4, 42)
    if mode == "narrow":
        c.emit(0xbc, 4, 4)
    if mode != "indirect":
        c.store(FP, -8, 4)
    c.alu("+", 6, 1)
    c.repeat_bounds[len(c.insns)] = 2
    c.branch("<", 6, 3, "head")
    c.finish(0)
    c.sections.append(("native " + name, len(c.insns)))
    c.insns[0] = 0x85, 0, 1, 0, len(c.insns) - 1, "local " + name
    c.branch("==", 3, 0, "failure")
    c.const(2, 255)
    c.finish(0)
    c.mark("failure")
    c.const(2, 256 if mode == "wide_error" else 0)
    c.finish(11)
    return c


class Transport(unittest.TestCase):
    def test_cyclic_spills_and_late_overwrites(self):
        for mode in ("copy", "restore", "indirect", "unrelated", "narrow", "wide_error"):
            with self.subTest(mode=mode):
                c = copied(mode)
                old = c.encode_linked()
                latch, = c.repeat_bounds
                simplify_returns(c)
                if mode in ("copy", "restore"):
                    self.assertEqual(len(c.insns) * 8, len(old[0]) - 8)
                    self.assertEqual(c.repeat_bounds, {latch - 1: 2})
                    self.assertEqual(c.insns[0][4] + 1, c.sections[-1][1])
                else:
                    self.assertEqual(c.encode_linked(), old)

    def test_every_surviving_instruction_and_edge(self):
        for src, removed in ((TIMETABLE, (7, 96)), (SENSOR, (1024,))):
            original, current = map(words, images(src))
            graphs, _, _ = linked_intervals(original)
            root = graphs[0]
            cuts = {pc for pc, (op, _, _, k) in enumerate(original)
                    if op == ALU["%"] and k in removed}
            self.assertEqual(len(cuts), len(removed))
            self.assertTrue(all(pc in root.reads for pc in cuts))
            if src == TIMETABLE:
                join, = [pc for pc in cuts if original[pc][3] == 96]
                self.assertTrue(any(loc < 0 for _, loc in root.origins(join)))

            def move(pc):
                self.assertNotIn(pc, cuts)
                return pc - sum(cut < pc for cut in cuts)

            self.assertEqual(len(current), len(original) - len(cuts))
            for pc, (op, regs, off, imm) in enumerate(original):
                if pc in cuts:
                    continue
                dest = move(pc)
                if op == 0x85:
                    imm = move(pc + 1 + imm) - dest - 1
                if op == 5 or op & ~8 in JUMPS.values():
                    off = move(pc + 1 + off) - dest - 1
                self.assertEqual(current[dest], (op, regs, off, imm))
            self.assertEqual(len(linked_intervals(current)[0]), len(graphs))


def timetable(period):
    # Independent model in elapsed minutes, before any packed-word arithmetic.
    for minute, route, earliest, trips, permit in (
            (0, 0, 0, 0, 1), (1439, 0, 0, 42, 1), (1439, 1, 17, 3, 1),
            (10079, 1, 10079, 40, 1), (10080, 0, 10079, 17, 1),
            (100, 2, 101, 3, 0), (100, 1, 101, MAX, 0),
            (MAX, 1, 0, 0, 0), (60, 0, 0, MAX, 0), (1607, 1, 1, 23, 0)):
        message = pack("<QBB", minute, route, permit)
        initial = pack("<QQQ", earliest, 999, trips)
        day, time = divmod(minute, 1440)
        slot = 96 * (day % 7) + (time // (period if route else 15)) % 96
        if route > 1:
            error = 751
        elif minute < earliest:
            error = 752
        elif max(minute, trips) == MAX:
            error = 11
        else:
            error = None if permit else 753
        state = initial if error else pack("<QQQ", minute + 1, slot, trips + 1)
        yield message, initial, state, error


def samples(divisor):
    for packet, channel, bias, ceiling, total, count, permit in (
            (0, 0, 0, 0, 0, 0, 1), (MAX, 63, 0, 1023, 17, 11, 1),
            ((5 << 58) + 93, 5, 4, 27, 100, 80, 1), (7, 0, 1, MAX, MAX - 2, MAX - 1, 1),
            (MAX, 12, MAX, 0, 0, 0, 0), (8, 0, MAX, 0, 0, 1, 0),
            (128, 0, 1, 32, MAX, 0, 0), (12, 0, 0, 4, MAX, 5, 0),
            (12, 0, 0, 4, 1, MAX, 0), (12, 0, 0, 4, 1, 6, 0)):
        message = pack("<QB", packet, permit)
        initial = pack("<6Q", channel, bias, ceiling, total, count, 777)
        calibrated = ((packet >> 2) & 1023) % divisor + bias
        if packet >> 58 != channel:
            error = 761
        elif calibrated > MAX:
            error = 11
        elif calibrated > ceiling:
            error = 762
        elif total + calibrated > MAX or count == MAX:
            error = 11
        else:
            error = None if permit else 763
        state = initial if error else pack("<6Q", channel, bias, ceiling,
                                           total + calibrated, count + 1, calibrated)
        yield message, initial, state, error


@unittest.skipIf(LiteSVM is None, "requires solders")
class SignedTransport(unittest.TestCase):
    def replay(self, src, cases, removed):
        baseline, image = images(src)
        self.assertEqual(len(baseline) - len(image), 8 * removed)
        if not removed:
            self.assertEqual(image, baseline)
        print(src.splitlines()[0], "ELF", sha256(baseline).hexdigest(), sha256(image).hexdigest())
        for message, initial, expected, error in cases:
            before, old_cu = execute(baseline, message, initial)
            after, cu = execute(image, message, initial)
            self.assertEqual(before, after)
            self.assertEqual(after[1:3], (expected, 10000))
            if error:
                self.assertIn(f"Custom({error})", after[0])
            else:
                self.assertIsNone(after[0])
                self.assertEqual(old_cu - cu, removed)
            self.assertLessEqual(cu, old_cu)
            print("transport", message.hex(), initial.hex(), error, "bytes", len(baseline),
                  len(image), "CU", old_cu, cu)

    def test_schedule_and_wider_alternate(self):
        for period in (30, 10):
            src = TIMETABLE.replace("/ 30", f"/ {period}")
            self.replay(src, timetable(period), 2 if period == 30 else 1)

    def test_samples_and_boundary_divisor(self):
        for divisor in (1024, 1023):
            src = SENSOR.replace("% 1024", f"% {divisor}")
            self.replay(src, samples(divisor), int(divisor == 1024))
