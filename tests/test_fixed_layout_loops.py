"""A bounded latch may reuse an entry displacement only when it is invariant."""
from hashlib import sha256
from importlib.util import find_spec
from struct import unpack_from
import unittest

from rb import ir
from rb.compiler import Compiler, compile_program
from rb.fixed_layout import plan
from rb.language import Program
from rb.profile import analyze
from rb.sbpf import Assembler, FP, LOG64
import test_fixed_layout as fixed


SAMPLE = """program samples
checked integers
input n:u64
account sensor signer mut owned tally:u64
for i in 0..n limit 1000
    sensor.tally = sensor.tally + i
done
accept
"""
PAY = """program installments
checked integers
input amount:u64
account left signer mut owned balance:u64
account right mut owned balance:u64
for i in 0..3
    left.balance = left.balance - amount
    right.balance = right.balance + amount
done
accept
"""


def samples():
    for n, start in [(0, 17), (1, 17), (2, 17), (1000, 17), (1001, 17),
                     (fixed.MAX, fixed.MAX), (4, fixed.MAX - 4)]:
        # Sum of the integers in [0, n), without simulating the loop.
        total = start + n * (n - 1) // 2
        code = 13 if n > 1000 else 11 if total > fixed.MAX else None
        yield (f"count-{n}", [fixed.word(start)], [fixed.word(n)],
               [fixed.word(start if code else total)], (0, code) if code else None)


def installments():
    for left, right, amount in [(9, 8, 2), (6, 0, 2), (5, 0, 2),
                                (8, fixed.MAX - 5, 2), (0, 11, 0)]:
        spent = 3 * amount
        valid = left >= spent and right + spent <= fixed.MAX
        before = [fixed.word(left), fixed.word(right)]
        after = [fixed.word(left-spent), fixed.word(right+spent)] if valid else before
        yield f"move-{left}-{right}", before, [fixed.word(amount)], after, None if valid else (0, 11)
    before = [fixed.word(8), fixed.word(3)]
    yield "late", before, [fixed.word(1), fixed.word(2)], before, (1, 11)
    yield "duplicate", before, [b""], before, (0, 2)
    yield "short", before, [b""], before, (0, 8)


class LoopInvariant(unittest.TestCase):
    def test_require_exact_map_and_native_latch(self):
        for case in ("stable", "drift", "spill", "lost", "call", "partial", "indexed",
                     "unmarked", "wrong count", "forward divergence", "extra latch"):
            c = Assembler()
            c.mov(6, 1)
            c.store(FP, -8, 6)
            c.const(2, 0)
            c.mark("body")
            c.load(4, 6, 88)
            if case == "drift":
                c.alu("+", 6, 8)
            elif case == "spill":
                c.store(FP, -8, 4)
            elif case == "lost":
                c.const(6, 0)
            elif case == "call":
                c.syscall(LOG64)
            elif case == "partial":
                c.store(FP, -8, 4, 1)
            elif case == "indexed":
                c.alu("+", 6, 2, reg=True)
            elif case == "forward divergence":
                c.branch("==", 4, 0, "join")
                c.alu("+", 6, 8)
                c.mark("join")
            elif case == "extra latch":
                c.jump("body")
            c.alu("+", 2, 1)
            if case != "unmarked":
                c.repeat_bounds[len(c.insns)] = 3 if case == "wrong count" else 2
            c.branch("<", 2, 3, "body")
            result = plan(c.insns, set(), c.labels, c.repeat_bounds)
            self.assertEqual(result is not None, case == "stable", case)

    def test_preserves_unrelated_blockers(self):
        for source in [SAMPLE.replace("owned tally", "owned prefix tally"),
                       PAY.replace("account right", "account x owned a:u64\n"
                                   "account y owned b:u64\naccount right"),
                       SAMPLE.replace("tally:u64", "tally:u64 arr:u64[1000]").replace(
                           "sensor.tally + i", "sensor.tally + sensor.arr[i]")]:
            blob = ir.encode(source, native_loops=True)
            self.assertEqual(compile_program(blob, **fixed.OPTS),
                             compile_program(blob, **fixed.OPTS, fixed_layout=True))

    def test_relocated_latch(self):
        for source, retries, opcode in [(SAMPLE, 999, 0xad), (PAY, 2, 0xa5)]:
            blob = ir.encode(source, native_loops=True)
            for enabled in (False, True):
                c = Compiler(Program(blob))
                for key, value in fixed.OPTS.items():
                    setattr(c, key, value)
                c.fixed_layout = enabled
                image = c.build()[0]
                (pc, observed), = c.repeat_bounds.items()
                self.assertEqual(observed, retries)
                op, regs, delta, imm = unpack_from("<BBhi", image, 120 + 8*pc)
                self.assertEqual((op, regs, imm), (opcode, 0x32, 0) if source == SAMPLE
                                 else (opcode, 2, retries + 1))
                self.assertEqual(pc+1+delta, c.labels[c.insns[pc][3]])
                self.assertLess(pc+1+delta, pc)
                self.assertGreater(analyze(c)["max_instructions"], retries)


@unittest.skipUnless(find_spec("solders"), "requires LiteSVM")
class LoopVM(unittest.TestCase):
    def test_receipts_and_costs(self):
        for source, cases in [(SAMPLE, samples), (PAY, installments)]:
            blob = ir.encode(source, native_loops=True)
            base, candidate = (compile_program(blob, **fixed.OPTS, fixed_layout=flag)[0]
                               for flag in (False, True))
            self.assertLess(len(candidate), len(base))
            print("loop inputs", sha256(source.encode()).hexdigest(), "ELFs",
                  [(len(im), sha256(im).hexdigest()) for im in (base, candidate)])
            for case in cases():
                with self.subTest(case=case[0]):
                    tx, old = fixed.LayoutVM.run_case(self, base, case)
                    same, new = fixed.LayoutVM.run_case(self, candidate, case)
                    self.assertEqual(tx, same)
                    self.assertLessEqual(new, old)
                    if case[-1] is None:
                        self.assertLess(new, old)
                    print(case[0], sha256(tx).hexdigest(), case[-1], old, new)

    def test_shared_incorrect_transfer_fails(self):
        wrong = PAY.replace("right.balance + amount", "right.balance + 1")
        for enabled in (False, True):
            image = compile_program(ir.encode(wrong, native_loops=True),
                                    **fixed.OPTS, fixed_layout=enabled)[0]
            with self.assertRaisesRegex(AssertionError, "move-9-8"):
                fixed.LayoutVM.run_case(self, image, next(installments()))
