"""Public-key slots and signed Token-2022 transfers in a fixed-capacity pool."""
from hashlib import sha256
import unittest

from scale.collections.benchmark import CAPACITIES, CONTROL, build
from scale.collections.replay import LiteSVM, replay


class Scale(unittest.TestCase):
    def test_capacity(self):
        sizes = []
        for n in CAPACITIES:
            control = build(n, expanded=True)
            candidate = build(n, expanded=False)
            # Retain the original, already expanded source as a separate
            # front-end control. Under the native policy both spellings
            # should select exactly the same instructions.
            from rb import ir
            from rb.compiler import Compiler
            from rb.language import Program
            from scale.collections.benchmark import source
            original = source(n, expanded=True)
            auto = Compiler(Program(ir.encode(original, native_loops=True)))
            auto.compact_errors = True
            self.assertEqual(auto.build()[0], candidate)
            sizes.append(len(candidate))
            self.assertEqual(len(control), 7032 + 576 * n)
            if n == 32:
                self.assertEqual(sha256(control).hexdigest(), CONTROL)
            print("Staking ELF", n, len(control), len(candidate))
        self.assertLess(max(sizes), 11648)
        self.assertEqual(len(set(sizes)), 1)


@unittest.skipIf(LiteSVM is None, "requires solders")
class Lifecycle(unittest.TestCase):
    def test_lifecycle(self):
        before, after = build(32, expanded=True), build(32, expanded=False)
        for phase in (0, 1):
            results = replay(before, after, phase)
            self.assertEqual(len(results), 50)
            self.assertEqual(sum(row["accepted"] for row in results.values()), 39)
            improved = 0
            for name, row in results.items():
                control, indexed = row["cu"]["expanded"], row["cu"]["indexed"]
                self.assertLessEqual(indexed, control, (phase, name))
                improved += indexed < control
            print("Staking CU", phase, {name: results[name]["cu"] for name in
                                       ("stake", "append 31", "unstake", "claim")}, "improved", improved)
            if phase == 1:
                for name, ceiling in (("stake", 4078), ("unstake", 3998), ("claim", 4004)):
                    self.assertLessEqual(results[name]["cu"]["indexed"], ceiling)
                self.assertLessEqual(max(row["cu"]["indexed"] for name, row in results.items()
                                         if name.startswith("append ")), 4078)

    def test_detailed_errors(self):
        replay(build(32, expanded=True, compact_errors=False),
               build(32, expanded=False, compact_errors=False), 1)
