"""Counterexamples and signed replays for scalar return identities."""
from hashlib import sha256
from struct import iter_unpack, pack
import unittest
from unittest.mock import patch

from rb import build_profile
from rb.machine_ssa_ranges import MAX, linked_intervals
from rb.machine_ssa_returns import simplify_returns
from rb.sbpf import ALU, Assembler, JUMPS
from tests.test_compact_families import LiteSVM, execute


CLOCK = """program dials
checked integers
input permit:u8
account meter signer mut owned left:u64 right:u64
native fn hour(x:u64) -> u64 = x % 24
native fn short_dial(x:u64) -> u64 = hour(x) % 20
native fn long_dial(x:u64) -> u64 = hour(x) % 60
meter.left = long_dial(meter.left)
meter.right = short_dial(meter.right)
require permit == 1 else 728
accept
"""
STATUS = """program status_word
checked integers
input permit:u8
account ledger signer mut owned flags:u64
native fn high_byte(x:u64) -> u64 = x / 72057594037927936
native fn advance(y:u64) -> u64 = high_byte(y + 1) % 256
ledger.flags = advance(ledger.flags)
require permit == 1 else 729
accept
"""


def build(source):
    _, compiler = build_profile.prepare(source, {})
    return compiler, compiler.build()[0]


def pair(source):
    with patch("rb.machine_ssa_returns.simplify_returns"):
        _, baseline = build(source)
    compiler, image = build(source)
    return baseline, image, compiler


def words(image):
    return list(iter_unpack("<BBhi", image[120:]))


def kernel(mask=255, *, failed=42, overwrite=False, store=False):
    """Two return paths. The caller checks status before reading r2."""
    c = Assembler()
    c.optimize = c.typed_integers = True
    c.verify_all = c.outlining = c.store_bounds = c.fixed_store_checks = False
    c.write_sections, c.expired_loop_slots = [], {}
    name = "__rbi_leaf_test"
    c.sections = [("entry", 0)]
    c.leaves = {name: [0]}
    c.emit(0x85, src=1)
    c.branch("!=", 0, 0, "reject")
    if overwrite:
        c.const(2, 999)
    c.alu("&", 2, mask)
    c.finish(0)
    c.mark("reject")
    c.finish(11)
    c.sections.append(("native " + name, len(c.insns)))
    c.insns[0] = (0x85, 0, 1, 0, len(c.insns) - 1, "local " + name)
    c.branch("==", 4, 0, "fail")
    c.const(2, 254)
    if store:
        c.store(1, 0, 2)
    c.finish(0)
    c.mark("fail")
    c.const(2, failed)
    c.finish(11)
    return c


class ReturnFacts(unittest.TestCase):
    def test_exact_relocation(self):
        for source, divisor in ((CLOCK, 60), (STATUS, 256)):
            baseline, image, compiler = pair(source)
            original, new = words(baseline), words(image)
            cut, = [i for i, row in enumerate(original) if row == (ALU["%"], 2, 0, divisor)]
            self.assertEqual(len(new), len(original) - 1)
            for pc, (op, regs, off, imm) in enumerate(original):
                if pc == cut:
                    continue
                moved = pc - int(pc > cut)
                if op == 0x85:
                    target = pc + 1 + imm
                    self.assertNotEqual(target, cut)
                    imm = target - int(target > cut) - moved - 1
                if op == 5 or op & ~8 in JUMPS.values():
                    target = pc + 1 + off
                    self.assertNotEqual(target, cut)
                    off = target - int(target > cut) - moved - 1
                self.assertEqual(new[moved], (op, regs, off, imm))
            graphs, _, _ = linked_intervals(new)
            entries = dict(compiler.sections)
            self.assertGreaterEqual(len(graphs), 3)
            self.assertEqual({i for i, row in enumerate(new) if row[0] == 0x85},
                             {i for sites in compiler.leaves.values() for i in sites})
            for name, sites in compiler.leaves.items():
                for i in sites:
                    self.assertEqual(i + 1 + new[i][3], entries["native " + name])

    def test_mask_boundary_and_all_exits(self):
        c = kernel()
        count = len(c.insns)
        simplify_returns(c)
        self.assertEqual(len(c.insns), count - 1)
        self.assertEqual(c.insns[0][4] + 1, c.sections[-1][1])
        self.assertEqual(c.labels["reject"], 4)
        self.assertEqual(c.insns[1][0], JUMPS["!="])
        for c in (kernel(253), kernel(127), kernel(failed=256),
                  kernel(overwrite=True), kernel(store=True)):
            before = c.encode_linked()
            simplify_returns(c)
            self.assertEqual(before, c.encode_linked())

    def test_keep_unresolved_or_protected_sites(self):
        for reason in ("displacement", "syscall", "numeric", "label", "protected"):
            c = kernel()
            if reason == "displacement":
                op, d, s, off, imm, text = c.insns[0]
                c.insns[0] = op, d, s, off, imm + 1, text
            if reason == "syscall":
                c.insns[0] = 0x85, 0, 0, 0, 99, "call"
            if reason == "numeric":
                c.insns[1] = JUMPS["!="], 0, 0, 3, 0, "branch"
            if reason == "label":
                c.labels["other"] = 2
            if reason == "protected":
                c.write_sections = [(0, 1)]
            before = c.encode_linked()
            simplify_returns(c)
            self.assertEqual(before, c.encode_linked(), reason)


@unittest.skipIf(LiteSVM is None, "requires solders")
class SignedReturns(unittest.TestCase):
    def replay(self, source, cases, removed):
        baseline, image, _ = pair(source)
        self.assertEqual(len(baseline) - len(image), removed * 8)
        if not removed:
            self.assertEqual(baseline, image)
        print(source.splitlines()[0], "ELF", sha256(baseline).hexdigest(), sha256(image).hexdigest())
        for permit, initial, expected, error in cases:
            old, old_cu = execute(baseline, bytes([permit]), initial)
            new, cu = execute(image, bytes([permit]), initial)
            self.assertEqual(new, old)
            self.assertEqual(new[1:3], (initial if error else expected, 10000))
            if error:
                self.assertIn(f"Custom({error})", new[0])
            else:
                self.assertIsNone(new[0])
            self.assertLessEqual(cu, old_cu)
            print("return", permit, initial.hex(), error, "bytes", len(baseline), len(image),
                  "CU", old_cu, cu)

    def test_shared_callee_different_limits(self):
        for limit in (60, 23):
            cases = []
            for a, b, permit in ((0, 0, 1), (23, 23, 1), (24, 19, 1), (MAX, MAX, 1), (41, 45, 0)):
                result = pack("<QQ", (a % 24) % limit, (b % 24) % 20)
                cases.append((permit, pack("<QQ", a, b), result, None if permit else 728))
            self.replay(CLOCK.replace("% 60", f"% {limit}"), cases, int(limit > 23))

    def test_increment_overflow_precedes_late_rejection(self):
        cases = []
        for x, permit in ((0, 1), ((1 << 56) - 1, 1), (MAX - 1, 1), (MAX, 1), (MAX, 0), (80, 0)):
            error = 11 if x == MAX else None if permit else 729
            expected = pack("<Q", ((x + 1) >> 56) % 256)
            cases.append((permit, pack("<Q", x), expected, error))
        self.replay(STATUS, cases, 1)
