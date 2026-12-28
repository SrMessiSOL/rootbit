"""Functional SDK interop. The last call is an experimental compiler adapter, not a new IR opcode."""
import re
from rb.compiler import Compiler
from rb.language import Program
from rb.ir import encode
from rb.sbpf import FP
from more_cases import *
from catalog import base

class GroupAdapter(Compiler):
    """Link a checked single-selector entry point to a standard Solana G2 addition syscall."""
    def statement(self,words):
        super().statement(words)
        if self.body_index != len(self.p.body)-2:return
        width=self.width
        assert self.p.input_size==1+2*width and not self.p.accounts and words[0]=='require'
        output=self.reserve(width)
        self.load(6,FP,self.in_data)
        if width==128:
            self.const(1,4)
            self.pointer(2,6,1)
            self.const(3,2*width)
            self.pointer(4,FP,output)
            self.emit(0x85,imm=0xae0c318b,text='call sol_alt_bn128_group_op')
        else:
            assert width==192
            self.const(1,134)
            self.const(2,0)
            self.pointer(3,6,1)
            self.pointer(4,6,1+width)
            self.pointer(5,FP,output)
            self.emit(0x85,imm=0xdd1c41a6,text='call sol_curve_group_op')
        self.check('!=',0,0,13)
        self.pointer(1,FP,output)
        self.const(2,width)
        self.emit(0x85,imm=0xa226d3eb,text='call sol_set_return_data')

def linked(width,tag):
    if (width,tag) not in ((128,0),(192,3)):raise ValueError('unsupported SDK operation')
    fields=' '.join(f'chunk{i}:pubkey' for i in range(width//16))
    source=f'program group_add\nchecked integers\ninput tag:u8 {fields}\nrequire tag == {tag}\naccept\n'
    compiler=GroupAdapter(Program(encode(source)))
    compiler.width=width
    return compiler.build()[0]

def execute(blob,payload):
    vm=LiteSVM()
    pid=Pubkey.from_bytes(bytes([222])*32)
    fee=Keypair.from_seed(bytes([71])*32)
    vm.airdrop(fee.pubkey(),10**9)
    vm.add_program(pid,blob)
    tx=Transaction.new_signed_with_payer([Instruction(pid,payload,[])],fee.pubkey(),[fee],vm.latest_blockhash())
    result=vm.send_transaction(tx)
    failed=isinstance(result,FailedTransactionMetadata)
    meta=result.meta() if failed else result
    return dict(cu=meta.compute_units_consumed(),error=str(result.err()) if failed else None,
                output=None if failed else bytes(meta.return_data().data).hex(),logs=meta.logs(),
                sha256=hashlib.sha256(blob).hexdigest(),bytes=len(blob))

def run():
    rows=[]
    for name,version,width,tag in [('bn254','before',128,0),('bls12-381','after',192,3)]:
        src=(base/'cryptography/bn254-to-bls12-381/bls-multisig'/version/'pinocchio/program/src/lib.rs').read_text(encoding='utf8')
        raw=src.split('pub const G2_GENERATOR:')[1].split('= [')[1].split('];')[0]
        point=bytes(int(x,16) for x in re.findall(r'0x([0-9a-fA-F]{2})',raw))
        assert len(point)==width
        pin=reference('cryptography/'+name+'/pinocchio')
        candidate=linked(width,tag)
        for case,payload in [('success',bytes([tag])+point*2),('short',bytes([tag])+point)]:
            a,b=[execute(blob,payload) for blob in (pin,candidate)]
            print(name,case,a['cu'],b['cu'],a['error'],b['error'])
            assert bool(a['error'])==bool(b['error'])==(case=='short') and a['output']==b['output'],(a['logs'],b['logs'])
            if case=='success':assert len(bytes.fromhex(a['output']))==width
            rows.append(dict(operation=name,case=case,pinocchio=a,adapter=b))
    Path('curve-results.json').write_text(json.dumps(rows,indent=2))
if __name__=='__main__':run()
