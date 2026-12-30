"""Composition and path specialization on exact linked images."""
import unittest
import z3 as z
from rb.checks import promise_vm as vm
from rb.branches import word
from rb.dispatch import bundle
import test_certify_linked_entry as fixture_module
from test_certify_linked_entry import FIRST, SECOND, RULE, OPTIONS


class Composition(unittest.TestCase):
    def test_preserved_call_boundary_and_actual_returns(self):
        # Two independent route bodies in the same actual linked image.
        image = bundle([(3,FIRST),(17,SECOND)],**OPTIONS)
        fixture = fixture_module.LinkedEntry()
        for source,rule,tag in ((FIRST,RULE,3),
                (SECOND,RULE.replace("== 3","== 17").replace("< 100","> 0").replace("+ 1","- 1"),17)):
            report = fixture.verify(image,source,rule,tag)
            self.assertEqual(report["status"],"proved",report)
            composition = report["linked_execution"]
            self.assertEqual(composition["prefix_coverage"],"proved")
            self.assertTrue(composition["continuations"])
            for cut in composition["continuations"]:
                self.assertEqual(cut["return_pc"],cut["call_pc"]+1)
                self.assertGreater(cut["entry_pc"],cut["return_pc"])
                self.assertEqual(cut["coverage"],"proved")
        wrong = bundle([(3,FIRST.replace("+ 1","+ 2")),(17,SECOND)],**OPTIONS)
        self.assertEqual(fixture.verify(wrong,FIRST,RULE,3)["claims"]["Effect"],"refuted")
        missing = bundle([(17,SECOND)],**OPTIONS)
        self.assertEqual(fixture.verify(missing,FIRST,RULE,3)["claims"]["Works"],"refuted")

    def test_continuation_transfers_actual_registers_and_return(self):
        code=[(0xb7,6,0,7),(0x85,0x10,0,2),(0x07,0,0,1),(0x95,0,0,0),
              (0xbf,0x60,0,0),(0x95,0,0,0)]
        direct,groups=vm.execute_composed(code,{}, {},local_calls=True)
        self.assertEqual(direct,[])
        self.assertEqual(len(groups),1)
        boundary,exits=groups[0]
        self.assertEqual((boundary.call_pc,boundary.state[0],boundary.state[5][-1][0]),(1,4,2))
        self.assertEqual(len(exits),1)
        self.assertTrue(z.is_true(z.simplify(exits[0][1]==word(8))))

    def test_guarded_rewriting_preserves_satisfying_assignments(self):
        lanes=[z.BitVec("lane"+str(i),64) for i in range(4)]
        x=z.BitVec("x",64)
        full=z.Concat(*lanes)
        for guard in (z.And(lanes[0]!=0,x==5), z.And(*(v==0 for v in lanes),x==5),
                      z.And(lanes[1]==0,x!=5),z.And(lanes[1]==0,lanes[1]!=0)):
            violation=z.If(full==0,x+1,x+2)!=6
            original=z.And(guard,violation)
            specialized=vm.guarded_goal(guard,violation)
            solver=z.SolverFor("QF_BV")
            solver.add(z.Xor(original,specialized))
            self.assertEqual(solver.check(),z.unsat)


if __name__=="__main__":
    unittest.main()
