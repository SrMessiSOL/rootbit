"""Regression tests through the normal Rootbit frontend and path verifier."""
import ast
import unittest
import z3 as z

from rb import ir
from rb.compiler import Compiler
from rb.bounded_paths import execute, read_bytes
from rb.language import Program
from rb.verify import verify, VerificationError


LOOP = """program sumrows
input delta:u64
account book mut owned total:u64
for i in 0..3
    book.total = book.total + delta
done
accept
"""

TAIL = """program fillrows
checked integers
input at:u64
account book mut owned prefix total:u64
require data_len(book) == 32 else 37
for i in 0..2
    store64(tail(book), at + i * 8, i + 19)
done
book.total = load64(book, 8 + at)
accept
"""


def check(source,prop):
    p = Program(ir.encode(source,native_loops=True))
    p.contracts.append((1,"ensures",ast.parse(prop,mode="eval").body))
    return verify(p)


class Bounded(unittest.TestCase):
    def test_compiler_path(self):
        for source,prop in [(LOOP,"book.total == old(book.total) + delta * 3"),(TAIL,"book.total == 19")]:
            p = Program(ir.encode(source,native_loops=True))
            p.contracts.append((1,"ensures",ast.parse(prop,mode="eval").body))
            c = Compiler(p)
            c.build(verify_all=True)
            self.assertEqual(c.verification["status"],"proved")

    def test_carried_state(self):
        prop = "book.total == old(book.total) + delta * 3"
        self.assertEqual(check(LOOP,prop)["status"],"proved")
        with self.assertRaises(VerificationError) as e:
            check(LOOP.replace("0..3","0..2"),prop)
        self.assertEqual(e.exception.result["status"],"counterexample")

    def test_dynamic_read_after_write(self):
        self.assertEqual(check(TAIL,"book.total == 19")["status"],"proved")
        with self.assertRaises(VerificationError) as e:
            check(TAIL.replace("8 + at","16 + at"),"book.total == 19")
        self.assertEqual(e.exception.result["status"],"counterexample")

    def test_overlap_and_bounds(self):
        t = execute(TAIL.replace("i * 8","i * 1"))
        s = z.Solver()
        s.add(t.ok,t.initial["at"]==7)
        self.assertEqual(s.check(),z.sat)
        s.add(t.env["book.total"]!=19+256*20)
        self.assertEqual(s.check(),z.unsat)
        s = z.Solver()
        s.add(t.ok,t.initial["at"]>15)
        self.assertEqual(s.check(),z.unsat)

    def test_break(self):
        src = TAIL.replace("    store64", "    if i == 1\n        break\n    end\n    store64")
        t = execute(src)
        s = z.Solver()
        s.add(t.ok,t.initial["at"]==0)
        self.assertEqual(s.check(),z.sat)
        s.add(read_bytes(t.memory["book"],z.IntVal(8),8)!=
              read_bytes(t.entry_memory["book"],z.IntVal(8),8))
        self.assertEqual(s.check(),z.unsat)

    def test_symbolic_trip_count(self):
        src = LOOP.replace("input delta:u64","input delta:u64 count:u64")
        src = src.replace("for i in 0..3","let seen = count\nfor i in 0..seen limit 3")
        self.assertEqual(check(src,"book.total == old(book.total) + delta * count")["status"],"proved")
        with self.assertRaises(VerificationError) as e:
            check(src,"count > 0")
        self.assertEqual(e.exception.result["status"],"counterexample")

    def test_while_checks_final_predicate(self):
        src = """program advance
checked integers
input n:u64
account book mut owned total:u64
book.total = 0
while book.total < n limit 3
    book.total = book.total + 1
done
accept
"""
        self.assertEqual(check(src,"book.total == n")["status"],"proved")
        self.assertEqual(check(src,"n <= 3")["status"],"proved")
        with self.assertRaises(VerificationError) as e:
            check(src,"n < 3")
        self.assertEqual(e.exception.result["status"],"counterexample")

    def test_no_accepting_path(self):
        src = LOOP.replace("for i","require delta == 18446744073709551615 else 5\nfor i")
        with self.assertRaises(VerificationError) as e:
            check(src,"book.total == 0")
        self.assertEqual(e.exception.result["status"],"inconclusive")
