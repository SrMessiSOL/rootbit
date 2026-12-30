"""Pruning uses path-local logical evidence, not a path quota heuristic."""
import unittest
import z3
from rb.branches import word
from rb.checks.promise_vm import execute


class GuardPruning(unittest.TestCase):
    def test_impossible_repeated_branch_never_executes_unsupported_code(self):
        x=z3.BitVec("x",64)
        code=[(0x79,0x12,0,0), (0x15,2,2,0), (0x15,2,2,0),
              (0x95,0,0,0), (0x95,0,0,0), (0xff,0,0,0)]
        memory={(1,0,8):x}
        exits=list(execute(code,memory,{}))
        self.assertEqual(len(exits),2)
        guards=[g for g,_,_ in exits]
        s=z3.SolverFor("QF_BV")
        s.add(z.Not(z.Xor(*guards)))
        self.assertEqual(s.check(),z3.unsat)
        # A feasible unsupported path must still fail closed.
        code[2]=(0x55,2,2,0)
        with self.assertRaisesRegex(ValueError,"unsupported instruction"):
            list(execute(code,memory,{}))
