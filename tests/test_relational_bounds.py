"""Relational proof-guided lowering, with independent VM negative controls."""
import ast
import struct
import unittest
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from rb import ir
from rb.compiler import Compiler,compile_program
from rb.language import Program
from rb.relational_bounds import RelationalBounds

MAX=2**64-1
FLAGS=dict(compact_math=True,register_alloc=True,typed_ranges=True,private_spills=True,
           word_proofs=True,path_bounds=True,bounded_ratios=True,compact_ratios=True,
           field_ranges=True,wide_ratio=True)
ROOT=Path(__file__).resolve().parents[1]
SOURCES=ROOT/'scale'/'relational-experiment'/'sources'
BASIC="""program restored
checked integers
input original:u64 grant:u64 refund:u64 late:u64
account result mut owned signer a:u64 b:u64
require grant <= original else 200
require refund <= grant else 201
let rest:u64 = original-grant
result.a = rest+refund
require late == 1 else 205
result.b = grant-refund
accept
"""
UNSAFE=BASIC.replace('require refund <= grant else 201\n','')
BRANCH="""program branch_refund
checked integers
input original:u64 grant:u64 flag:u64
account result mut owned signer a:u64 b:u64
require grant <= original else 200
var part:u64 = grant
if flag == 1
  part = 0
end
let rest:u64 = original-grant
result.a = rest+part
result.b = grant-part
accept
"""
BAD_BRANCH=BRANCH.replace('part = 0','part = 18446744073709551615')
RELOAD="""program reloaded
checked integers
input amount:u64
account result mut owned signer a:u64 b:u64
let original:u64 = result.a
require original <= 100 else 200
result.a = 18446744073709551615
result.b = result.a + amount
accept
"""
LOOP="""program looped
checked integers
input original:u64 grant:u64 n:u64
account result mut owned signer a:u64 b:u64
require grant <= original else 200
var total:u64 = original-grant
for i in 0..n limit 4
 total = total+grant
done
result.a = total
accept
"""

def compile_with_report(src,enabled):
    c=Compiler(Program(ir.encode(src)))
    for k,v in FLAGS.items():setattr(c,k,v)
    c.relational_bounds=enabled
    result=c.build()
    return result[0],c.relational_report

class PolicyTests(unittest.TestCase):
    def test_opt_in_policy(self):
        with self.assertRaises(ValueError):compile_program(ir.encode(BASIC),relational_bounds=True)
        with self.assertRaises(ValueError):compile_program(ir.encode(BASIC),**FLAGS,relational_bounds=1)


@unittest.skipUnless(find_spec("z3"), "Z3 required for relational proofs")
class ProofTests(unittest.TestCase):
    def test_positive_independent_programs_and_api(self):
        for n in ('refund','move'):
            src=(SOURCES/f'{n}.root').read_text()
            a,_=compile_with_report(src,False);b,r=compile_with_report(src,True)
            self.assertEqual(len(a)-len(b),24)
            self.assertEqual(len(r['proofs']),1)
            self.assertEqual(compile_program(ir.encode(src),**FLAGS,relational_bounds=True)[0],b)
            import z3
            for p in r['proofs']:
                q=z3.Solver();q.from_string(p['smt2']);self.assertEqual(q.check(),z3.unsat)

    def test_unknown_budget_keeps_guard(self):
        p=Program(ir.encode(BASIC));a=RelationalBounds(p,max_queries=0)
        node=ast.BinOp(ast.Name(id='original'),ast.Add(),ast.Constant(0))
        a.before(['let','test','=',node],1)
        self.assertFalse(a.safe(node))

    def test_solver_work_limit_retains_unproved_check(self):
        # A tiny budget cannot justify this subtraction, even though it
        # follows from the prior guard. Never fall back to a timeout.
        p=Program(ir.encode(BASIC))
        for budget,expected in ((0,False),(1,False),(100000,True)):
            proof=RelationalBounds(p,work_limit=budget)
            test=ast.parse('grant <= original',mode='eval').body
            node=ast.parse('original - grant',mode='eval').body
            proof.before(['require',test],1)
            proof.before(['let','rest','=',node],2)
            self.assertIs(proof.safe(node),expected)
            self.assertEqual(len(proof.proofs),int(expected))
            if budget==1:
                self.assertEqual(proof.unknown,1)

    def test_repeat_build_after_unrelated_solver_work(self):
        # This branchy program produced different bytes under a 150 ms
        # wall-clock limit. Exercise the whole compiler, not just a query.
        source=(ROOT/'scale'/'timelock.root').read_text()
        policy=dict(FLAGS,scalar_cleanup=True,relational_bounds=True)
        first=compile_program(ir.encode(source),**policy)[0]
        compile_with_report(BRANCH,True)
        self.assertEqual(first,compile_program(ir.encode(source),**policy)[0])

    def test_shared_ast_cannot_learn_its_own_prior_evaluation(self):
        p=Program(ir.encode(BASIC))
        a=RelationalBounds(p)
        node=ast.BinOp(ast.Name(id='original'),ast.Add(),ast.Name(id='refund'))
        repeated=ast.BinOp(node,ast.Sub(),node)
        a.before(['let','test','=',repeated],1)
        self.assertFalse(a.safe(node))

    def test_branch_relation_across_assignment_and_join(self):
        a,_=compile_with_report(BRANCH,False);b,r=compile_with_report(BRANCH,True)
        self.assertTrue(r['proofs'],r)
        self.assertLess(len(b),len(a))

    def test_guard_missing_first_error_preserved(self):
        a,_=compile_with_report(UNSAFE,False);b,r=compile_with_report(UNSAFE,True)
        self.assertEqual(a,b)
        self.assertFalse(r['proofs'])

    def test_branch_can_invalidate_relation(self):
        a,_=compile_with_report(BAD_BRANCH,False);b,r=compile_with_report(BAD_BRANCH,True)
        self.assertEqual(a,b)
        self.assertFalse(r['proofs'])

    def test_account_reload_not_stale(self):
        a,_=compile_with_report(RELOAD,False);b,r=compile_with_report(RELOAD,True)
        self.assertEqual(a,b)
        self.assertFalse(r['proofs'])

    def test_native_loop_fallback(self):
        self.assertEqual(compile_with_report(LOOP,False)[0],compile_with_report(LOOP,True)[0])

    def test_cli_explicit_opt_in(self):
        import subprocess,sys,tempfile
        src=SOURCES/'refund.root'
        with tempfile.TemporaryDirectory() as tmp:
            a=Path(tmp)/'base.so'; b=Path(tmp)/'proof.so'
            for flags,out in (([],a),(['--relational-bounds'],b)):
                result=subprocess.run([sys.executable,str(ROOT/'rootbit.py'),str(src),
                    '--optimize-checked',*flags,'-o',str(out)],capture_output=True)
                self.assertEqual(result.returncode,0,result.stderr+result.stdout)
            self.assertLess(b.stat().st_size,a.stat().st_size)
            bad=subprocess.run([sys.executable,str(ROOT/'rootbit.py'),str(src),'--relational-bounds',
                 '-o',str(Path(tmp)/'bad.so')],capture_output=True)
            self.assertNotEqual(bad.returncode,0)

@unittest.skipUnless(find_spec("solders") and find_spec("z3"),
                     "solders and Z3 required for VM comparison with proofs")
class VMTests(unittest.TestCase):
    def run_cases(self,src,cases):
        from solders.account import Account
        from solders.instruction import AccountMeta,Instruction
        from solders.keypair import Keypair
        from solders.litesvm import LiteSVM
        from solders.pubkey import Pubkey
        from solders.transaction import Transaction
        from solders.transaction_metadata import FailedTransactionMetadata
        from solders.transaction_status import TransactionErrorInstructionError,InstructionErrorCustom
        p=Keypair.from_seed(bytes([91])*32);a=Keypair.from_seed(bytes([92])*32)
        pid=Pubkey.from_bytes(bytes([93])*32)
        receipts=[]
        for enable in (False,True):
            raw,_=compile_with_report(src,enable);vm=LiteSVM().with_transaction_history(0);vm.add_program(pid,raw)
            before=Account(10**8,struct.pack('<QQ',10,20),pid);vm.set_account(p.pubkey(),Account(10**12,b'',Pubkey.default()))
            rows=[]
            for args,code,post in cases:
                vm.set_account(a.pubkey(),before)
                tx=Transaction.new_signed_with_payer([Instruction(pid,struct.pack('<'+'Q'*len(args),*args),[AccountMeta(a.pubkey(),True,True)])],p.pubkey(),[p,a],vm.latest_blockhash())
                result=vm.send_transaction(tx)
                actual=0
                if isinstance(result,FailedTransactionMetadata):
                    e=result.err();actual=e.err.code if isinstance(e,TransactionErrorInstructionError) and isinstance(e.err,InstructionErrorCustom) else str(e)
                self.assertEqual(actual,code,(enable,args))
                state=vm.get_account(a.pubkey())
                self.assertEqual(state,before if code else Account(before.lamports,struct.pack('<QQ',*post),pid))
                rows.append((actual,bytes(state.data)))
            receipts.append(rows)
        self.assertEqual(*receipts)
    def test_missing_proof_error_order(self):
        self.run_cases(UNSAFE,[((MAX,1,2,0),11,None),((10,3,4,0),205,None),
                              ((10,3,4,1),11,None),((10,3,2,1),0,(9,1))])
    def test_join_and_invalidated_branch(self):
        self.run_cases(BRANCH,[((MAX,7,0),0,(MAX,0)),((MAX,7,1),0,(MAX-7,7)),((2,3,1),200,None)])
        self.run_cases(BAD_BRANCH,[((10,3,1),11,None),((10,3,0),0,(10,0))])
    def test_reload_and_rollback(self):
        self.run_cases(RELOAD,[((1,),11,None),((0,),0,(MAX,MAX))])
