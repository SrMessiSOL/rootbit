"""Machine-local recovery of previously materialized scalar reads and writes."""
import unittest
from importlib.util import find_spec
from unittest.mock import patch
from random import Random

from rb import ir
from rb.compiler import Compiler, compile_program
from rb.language import Program
from rb.registers import reaching_words, register_only_ratio_calls, retire_dead_call_spills
from rb.sbpf import FP, LOAD, STORE
from test_scalar_cleanup import LiteSVM, machine, replay_words, OPTIONS, MAX

RATE = """program dispatch_credit
checked integers
fn proportion(x:u64,y:u64,d:u64) -> u64 = u64(u128(x)*u128(y)/u128(d))
input mode:u64 x:u64 y:u64 d:u64
account state mut owned latest:u64 shipped:u64
require mode <= 1 else 6010
require d > 0 else 6011
var amount = x
if mode == 1
amount = y
end
let part = proportion(amount,y,d)
state.latest = part
require part <= x else 6012
state.shipped = state.shipped+part
accept
"""
POLICY = dict(**OPTIONS, private_spills=True, compact_ratios=True,
              path_bounds=True, bounded_ratios=True, word_proofs=True, wide_ratio=True)

def ratio_machine():
    c = machine()
    c.ratios = {"muldiv"}
    c.typed_ranges = c.typed_integers = c.optimize = True
    c.outlining = False
    c.compact_ratios = c.bounded_ratios = c.wide_ratio = True
    c.input_loads = {}
    return c


class Recovery(unittest.TestCase):
    def test_join_retains_only_agreed_private_equivalence(self):
        for agree in (True, False):
            c = machine()
            c.const(2, 23)
            c.store(FP,-8,2)
            c.branch("==", 1, 0, "join")
            c.const(2, 42)
            if agree:
                c.store(FP,-8,2)
            c.mark("join")
            c.load(2, FP,-8)
            c.check("==",2,0,35)
            n=len(c.insns)
            reaching_words(c)
            self.assertEqual(len(c.insns), n-int(agree))

    def test_input_reload_and_idempotent_store(self):
        c=machine()
        c.load(2,1,24)
        c.store(FP,-8,2)
        c.branch("==",2,0,"join")
        c.store(FP,-8,2)
        c.mark("join")
        c.load(2,1,24)
        c.check("==",2,99,35)
        reaching_words(c)
        self.assertEqual([i[0] for i in c.insns], [LOAD[8], STORE[8], 0x15, 0x15])

    def test_barriers(self):
        for reason in ("alias", "partial", "call", "base", "loop", "protected", "input_write"):
            with self.subTest(reason=reason):
                c=machine()
                c.load(2,1,24)
                if reason == "alias":
                    c.pointer(4,FP,-8); c.store(4,0,5)
                elif reason == "partial":
                    c.store(FP,-7,5,1)
                elif reason == "call":
                    c.emit(0x85)
                elif reason == "base":
                    c.alu("+",1,8)
                elif reason == "loop":
                    c.mark("loop")
                elif reason == "protected":
                    c.sections=[("begin",len(c.insns)),("end",len(c.insns)+1)]; c.write_sections=[(0,1)]
                elif reason == "input_write":
                    c.store(1,24,5)
                c.load(2,1,24)
                if reason == "loop":
                    c.branch("==",2,0,"loop")
                before=list(c.insns)
                reaching_words(c)
                self.assertEqual(before,c.insns)

    def test_summary_fails_closed_on_callee_memory_and_unknown_calls(self):
        c=ratio_machine()
        c.const(2,3)
        c.store(FP,-8,2)
        c.emit(0x85,src=1,text="local ratio")
        self.assertEqual(register_only_ratio_calls(c),{2})
        with patch("rb.ratio.ratio",lambda probe:probe.load(2,1,0)):
            self.assertEqual(register_only_ratio_calls(c),set())
            before=list(c.insns)
            retire_dead_call_spills(c)
            self.assertEqual(before,c.insns)
        retire_dead_call_spills(c)
        self.assertFalse(any(i[0]==STORE[8] for i in c.insns))
        c=ratio_machine()
        c.const(2,3);c.store(FP,-8,2);c.emit(0x85,src=1,text="local other")
        before=list(c.insns);retire_dead_call_spills(c)
        self.assertEqual(before,c.insns)

    def test_still_live_after_pure_call_is_not_erased(self):
        c=ratio_machine()
        c.const(2,3);c.store(FP,-8,2);c.emit(0x85,src=1,text="local ratio")
        c.load(2,FP,-8);c.check("==",2,0,35)
        before=list(c.insns);retire_dead_call_spills(c)
        self.assertEqual(before,c.insns)

    def test_actual_linked_ratio_has_no_memory_operations(self):
        c=Compiler(Program(ir.encode(RATE)))
        for k,v in POLICY.items():
            setattr(c,k,v)
        c.scalar_cleanup=True
        c.build()
        # Check the actual linked machine function, not the abstract label.
        leaf=c.insns[c.labels["ratio"]:c.labels["bad_ratio"]]
        self.assertTrue(leaf)
        self.assertFalse(any(op in set(LOAD.values())|set(STORE.values())|{0x85,0x72,0x7a}
                             for op,*_ in leaf))

    @unittest.skipIf(LiteSVM is None, "solders required for signed transactions")
    def test_independent_signed_oracle(self):
        images=[compile_program(ir.encode(RATE),**POLICY,scalar_cleanup=f)[0] for f in (False,True)]
        rng=Random(20261229)
        cases=[(0,9,2,3,0),(1,9,2,3,0),(2,9,2,3,0),(0,9,2,0,0),
               (0,MAX,MAX,1,0),(1,1,9,1,0),(0,2,1,1,MAX)]
        cases += [(rng.randrange(2),rng.randrange(1000),rng.randrange(1000),
                   rng.randrange(1,1000),rng.choice((0,MAX))) for _ in range(50)]
        for mode,x,y,d,old in cases:
            expected=(6010 if mode>1 else 6011 if d==0 else 0)
            part=0 if expected else (y if mode else x)*y//d
            if not expected:
                expected=11 if part>MAX else 6012 if part>x else 11 if part+old>MAX else 0
            initial=(88,old)
            receipts=[replay_words(im,initial,(mode,x,y,d)) for im in images]
            self.assertEqual(receipts[0][0],receipts[1][0])
            error,account,*_=receipts[1][0]
            if expected:
                self.assertIn("Custom("+str(expected)+")",error)
            else:
                self.assertIsNone(error)
                self.assertEqual(int.from_bytes(account.data[:8],"little"),part)
                self.assertEqual(int.from_bytes(account.data[8:],"little"),old+part)
            self.assertLessEqual(receipts[1][1],receipts[0][1])

    @unittest.skipUnless(find_spec("z3"), "Z3 required for the symbolic proof")
    def test_z3_join_and_store_identity(self):
        import z3 as z
        flag=z.Bool("flag");a,b=z.BitVecs("a b",64)
        # Each edge establishes the equality independently, even if the
        # stored values differ. With only one reaching definition it fails.
        register=z.If(flag,a,b);frame=z.If(flag,a,b)
        solver=z.Solver();solver.add(register!=frame)
        self.assertEqual(solver.check(),z.unsat)
        solver=z.Solver();solver.add(register!=a)
        self.assertEqual(solver.check(),z.sat)
