"""Independent arithmetic bridge tests; only UNSAT may discharge a goal."""
import unittest
import z3 as z
from rb.checks.promise_linear import abstract_unsat, IntegerAbstraction


class LinearProofs(unittest.TestCase):
    def test_wide_carry_and_reordered_sums(self):
        a,b,c=z.BitVecs("a b c",64)
        summed=a+b
        final=summed+c
        widened=z.ZeroExt(2,a)+z.ZeroExt(2,b)+z.ZeroExt(2,c)
        permitted=z.And(z.UGE(summed,a),z.UGE(final,summed))
        self.assertTrue(abstract_unsat(z.And(permitted,z.UGT(widened,2**64-1))))
        self.assertTrue(abstract_unsat(z.And(permitted,z.ZeroExt(2,final)!=widened)))
        self.assertFalse(abstract_unsat(z.And(z.UGE(summed,a),z.UGT(widened,2**64-1))))

    def test_extract_and_signed_lanes(self):
        x=z.BitVec("x",16)
        lo=z.Extract(7,0,x)
        hi=z.Extract(15,8,x)
        self.assertTrue(abstract_unsat(z.Concat(hi,lo)!=x))
        self.assertTrue(abstract_unsat(z.And(hi==255,z.SignExt(16,x)>=0)))
        self.assertFalse(abstract_unsat(z.Concat(lo,hi)!=x))

    def test_unsupported_terms_are_not_assumed(self):
        x,y=z.BitVecs("x y",64)
        unknown=x&y
        self.assertFalse(abstract_unsat(unknown!=0))
        # No false proof even when the unsupported relation is not modeled.
        self.assertFalse(abstract_unsat(z.And(x==0,unknown!=0)))
        self.assertTrue(abstract_unsat(z.And(unknown==5,unknown!=5)))

    def test_small_concrete_assignments_extend_to_abstraction(self):
        x,y=z.BitVecs("x4 y4",4)
        values=[x+y,x-y,-x,~x,z.ZeroExt(2,x),z.SignExt(2,x),
                z.Concat(x,y),z.Extract(4,2,z.Concat(x,y)),x<<1,z.LShR(y,2),
                z.If(z.ULT(x,y),x,y),x*y]
        bridge=IntegerAbstraction()
        terms=[bridge.term(v) for v in values]
        bx,by=bridge.term(x),bridge.term(y)
        solver=z.SolverFor("QF_LIA")
        solver.add(*bridge.constraints)
        for a,b in ((0,0),(15,15),(15,1),(0,15),(8,2),(3,5)):
            solver.push()
            solver.add(bx==a,by==b)
            for expr,translated in zip(values,terms,strict=True):
                actual=z.simplify(z.substitute(expr,(x,z.BitVecVal(a,4)),(y,z.BitVecVal(b,4))))
                solver.add(translated==actual.as_long())
            self.assertEqual(solver.check(),z.sat)
            solver.pop()


if __name__=="__main__":
    unittest.main()
