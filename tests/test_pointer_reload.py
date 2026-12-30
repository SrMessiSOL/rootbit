"""A linked field proof must still see a base reload after a branch join."""
from types import SimpleNamespace
import unittest

from rb.checks.check_reads import retained_base
from rb.registers import reaching_words
from rb.sbpf import FP, LOAD
from test_scalar_cleanup import machine


def branch(storage):
    c = machine()
    c.p = SimpleNamespace(accounts={}, group={})
    c.lookup_accounts = {}
    if storage:
        accounts = c.lookup_accounts if storage == "lookup" else getattr(c.p, storage)
        accounts["cell"] = SimpleNamespace(slot=-8)
    c.mov(5, 1)
    c.store(FP, -8, 5)
    c.branch("==", 2, 0, "write")
    c.const(3, 42)
    c.mark("write")
    c.load(5, FP, -8)
    c.store(5, 88, 3)
    reaching_words(c)
    return c


class PointerReload(unittest.TestCase):
    def test_keep_pointer_on_all_paths(self):
        for group in ("accounts", "group", "lookup"):
            with self.subTest(group=group):
                c = branch(group)
                code = [row[:5] for row in c.insns]
                entry = c.labels["write"]
                self.assertEqual(code[entry], (LOAD[8], 5, FP, -8, 0))
                self.assertEqual(retained_base(code, {entry: {2}}, 0, len(code)-1, -8), entry)
                # The old rewrite exposed a second incoming edge at the store.
                del code[entry]
                with self.assertRaisesRegex(ValueError, "alternate entry"):
                    retained_base(code, {entry: {2}}, 0, len(code)-1, -8)

    def test_unrelated_scalar_is_still_recovered(self):
        c = branch(None)
        self.assertFalse(any(i[:4] == (LOAD[8], 5, FP, -8) for i in c.insns))
