"""A branch is useful only when its alternate successor can be reached."""
import unittest
from unittest.mock import patch
from struct import pack

from rb import ir
from rb.compiler import compile_program
from rb.dispatch import bundle
from rb.registers import retire_private
from rb.outline import share_regions
from rb.sbpf import Assembler, elf
from test_outline import LiteSVM, calls, run


def route_pair(symbol, checked, reject):
    compilers, handlers = {}, {}
    for k in range(2):
        c = Assembler()
        c.typed_ranges = checked
        c.const(0, k + 3)
        c.const(2, 0)
        expected = 0
        for i in range(151):
            if reject and i == 75:
                c.check("==", 2, expected, 91)
            c.alu(symbol, 2, i)
            expected = expected + i if symbol == "+" else expected ^ i
        c.check("!=", 0, k + 3, 79)
        c.check("!=", 2, expected, 80)
        compilers[k], handlers[k] = c, c.link()[0]
    tail = share_regions(compilers, handlers)
    assert tail
    return elf(handlers[0] + handlers[1] + tail)


LIMIT = """program sampler
checked integers
input tag:u8 n:u64
account meter mut owned reading:u64
for i in 0..n limit 1
    if tag == 4
        break
    end
    meter.reading = meter.reading + i + 1
done
accept
"""


class PassBoundary(unittest.TestCase):
    def test_spill_removal_does_not_change_outlining_inputs(self):
        routes = [(1, LIMIT), (2, LIMIT.replace("reading + i", "reading + 2 * i"))]
        for outline in (False, True):
            with patch("rb.registers.retire_private", wraps=retire_private) as retire:
                bundle(routes, typed_ranges=True, register_alloc=True, outline=outline)
                self.assertEqual(retire.call_count, 0 if outline else 2)


@unittest.skipIf(LiteSVM is None, "requires solders")
class CallStatus(unittest.TestCase):
    def test_success_only_and_rejecting_regions(self):
        for op in ("+", "^"):
            for reject in (False, True):
                old, new = (route_pair(op, enabled, reject) for enabled in (False, True))
                self.assertEqual(sum(calls(new).values()), 2)
                before, old_cu = run(old)
                after, new_cu = run(new)
                self.assertEqual(before, after)
                if reject:
                    self.assertIn("Custom(91)", after[0])
                    self.assertEqual(new, old)
                else:
                    self.assertIsNone(after[0])
                    self.assertEqual(len(old)-len(new), 32)
                    self.assertEqual(old_cu-new_cu, 1)

    def test_one_trip(self):
        blob = ir.encode(LIMIT)
        old, new = (compile_program(blob, optimize=mode)[0] for mode in (False, True))
        self.assertLess(len(new), len(old))
        for tag, n in ((1, 0), (1, 1), (4, 1), (1, 2), (1, 2**64-1)):
            args = dict(tag=tag, arg=n, words=(41,))
            before, _ = run(old, **args)
            after, _ = run(new, **args)
            self.assertEqual(before, after)
            self.assertEqual(after[1].data, pack("<Q", 42 if (tag, n) == (1, 1) else 41))
            self.assertEqual(after[0] is not None, n > 1)
        longer = ir.encode(LIMIT.replace("limit 1", "limit 2"))
        after, _ = run(compile_program(longer)[0], tag=1, arg=2, words=(41,))
        self.assertEqual(after[1].data, pack("<Q", 44))
