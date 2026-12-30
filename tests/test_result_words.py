"""A saved output must survive clobbers. Preserve every original error and rollback."""
from hashlib import sha256
from importlib.util import find_spec
import json
import unittest

from rb import ir
from rb.compiler import compile_program
from rb.result_words import promote
from rb.sbpf import Assembler, FP, LOAD, STORE, LOG64
import test_combined_scalar as oracle


def sample(reason):
    c = Assembler()
    c.sections, c.write_sections, c.verify_all = [], [], False
    c.reserve(16)
    c.load(2, 1, 96)
    c.store(FP, -8, 2)
    if reason in ("clobbered", "early", "blocked"):
        c.const(2, 93)
    if reason == "blocked":
        c.check("==", 3, 0, 444)
    if reason == "join":
        c.mark("alternative")
    if reason == "read":
        c.load(6, FP, -8)
    if reason == "partial":
        c.store(FP, -7, 3, 1)
    if reason == "indirect":
        c.store(3, 0, 2)
    if reason == "call":
        c.syscall(LOG64)
    if reason == "busy":
        for reg in range(2, 10):
            c.const(reg, reg)
    if reason == "protected":
        c.write_sections = [(0, 1)]
    c.check("==", 2, 0, 456)
    c.store(1, 112, 2)
    c.load(3, FP, -8)
    c.store(1, 104, 3)
    if reason in ("live", "early", "blocked"):
        c.store(1, 120, 3)
    if reason == "later":
        c.load(4, FP, -8)
    return c


class ResultWords(unittest.TestCase):
    def test_keep_source_or_snapshot_before_overwrite(self):
        for reason, saved in (("untouched", 2), ("clobbered", 1)):
            c = sample(reason)
            old = list(c.insns)
            promote(c)
            self.assertEqual(len(c.insns), len(old) - saved)
            self.assertEqual(c.insns[-1][:2], (STORE[8], 1))
            self.assertEqual(c.insns[-1][3], 104)
            self.assertEqual([i for i in c.insns if i[0] == LOAD[8]], [old[0]])
            self.assertEqual(c.insns[-3:-1], old[-4:-2])
            if reason == "clobbered":
                saved_reg = c.insns[-1][2]
                self.assertNotIn(saved_reg, (1, 2, 3, FP))
                self.assertEqual(c.insns[1][:3], (0xbf, saved_reg, 2))
            else:
                self.assertEqual(c.insns[-1][2], 2)

    def test_decline(self):
        for reason in ("join", "read", "partial", "indirect", "call", "busy",
                       "protected", "blocked", "later"):
            c = sample(reason)
            original = list(c.insns)
            promote(c)
            self.assertEqual(original, c.insns, reason)

    def test_live_result_reconstructs_the_original_register(self):
        for reason in ("live", "early"):
            c = sample(reason)
            old = list(c.insns)
            promote(c)
            self.assertEqual(len(c.insns), len(old) - 1)
            self.assertEqual(c.insns[-2:], old[-2:])
            position = 1 if reason == "early" else -3
            self.assertEqual(c.insns[position][:3], (0xbf, 3, 2))

    def test_explicit_opt_in_only(self):
        blob = ir.encode(oracle.METER)
        opts = dict(oracle.OPTS, fixed_layout=True, scalar_cleanup=True)
        self.assertEqual(compile_program(blob, **opts),
                         compile_program(blob, result_words=False, **opts))
        for update in (dict(scalar_cleanup=False), dict(fixed_layout=False), dict(result_words=1)):
            with self.assertRaisesRegex(ValueError, "result words"):
                compile_program(blob, **{**opts, "result_words": True, **update})

    @unittest.skipUnless(find_spec("z3") and find_spec("solders"), "requires Z3 and LiteSVM")
    def test_signed_delayed_outputs(self):
        desk = oracle.RESERVE.replace("desk.used = occupied + take", "let saved:u64 = occupied + take")
        desk = desk.replace("accept", "desk.used = saved\naccept")
        meter = oracle.METER.replace("logbook.duration = first + second", "let saved:u64 = first + second")
        meter = meter.replace(" + logbook.duration", " + saved").replace("accept", "logbook.duration = saved\naccept")
        opts = dict(oracle.OPTS, fixed_layout=True, scalar_cleanup=True, relational_bounds=True)
        vm = oracle.CombinedScalar()
        for src, model in ((desk, oracle.reserve), (meter, oracle.meter)):
            rows = list(oracle.cases(model))
            images = [compile_program(ir.encode(src), **opts, result_words=flag)[0]
                      for flag in (False, True)]
            baseline, candidate = [vm.replay(im, model, rows) for im in images]
            self.assertLessEqual(len(images[1]), len(images[0]))
            for a, b in zip(baseline, candidate, strict=True):
                self.assertEqual(a["tx"], b["tx"])
                self.assertLessEqual(b["cu"], a["cu"])
            if __name__ == "__main__":
                print(json.dumps(dict(program=model.__name__, options=opts, seed=oracle.SEED,
                                      source_sha256=sha256(src.encode()).hexdigest(),
                                      elf_sha256=[sha256(x).hexdigest() for x in images],
                                      elf_bytes=list(map(len, images)), baseline=baseline, candidate=candidate)))
        wrong = desk.replace("desk.used = saved", "desk.used = take")
        for flag in (False, True):
            image = compile_program(ir.encode(wrong), **opts, result_words=flag)[0]
            with self.assertRaisesRegex(AssertionError, "account effect"):
                vm.replay(image, oracle.reserve, [next(oracle.cases(oracle.reserve))])


if __name__ == "__main__":
    unittest.main()
