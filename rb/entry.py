"""Recognize validated loader and canonical PDA instruction sequences in linked code.

This checks a restricted ABI grammar independently of the assembler listing.
The cryptographic operations are trusted Solana syscall contracts.
"""
import ast
import z3 as z
from .language import address, check, SPL, SPL22
from .sbpf import SHA256, CURVE_POINT, FIND_PDA


class Entry:
    def __init__(self,m,end):
        self.m=m
        self.p=m.ref.p
        check(not self.p.remaining and not any(a.alias or a.pinned or a.interface or "token_interface" in a.flags for a in self.p.accounts.values()),"dynamic interface proofs unavailable")
        check(not any(isinstance(s,ast.Call) and ast.unparse(s.func)=="explicit_bump" for _,_,seeds in self.p.pdas for s in seeds),"explicit bump proofs unavailable")
        self.end=end
        self.pc=0
        self.cached=None

    def take(self,op,d=0,s=0,off=0,imm=0):
        pc=self.pc
        check(pc<self.end,'truncated entry')
        actual=self.m.code[pc]
        check(actual==(op,d+16*s,off,(imm+2**31)%2**32-2**31),
              f'entry mismatch at PC {pc}: expected {op:#x} r{d}, r{s}, {off}, {imm}, got {actual}')
        self.pc+=1

    def branch(self,op,d,imm=0,s=0,target=None):
        offset=self.m.code[self.pc][2]
        self.take(op,d,s,offset,imm)
        dest=self.pc+offset
        if target is None:self.m.rejection(dest,self.end)
        else:check(dest==target,'incorrect entry jump target')

    def token_state(self,a):
        if "allow_frozen" in a.flags:
            self.take(0x71,2,1,196)
            self.branch(0x15,2,0)
            self.branch(0x25,2,2)
        else:self.byte(196,1)

    def byte(self,off,value):
        self.take(0x71,2,1,off)
        self.branch(0x55,2,value)

    def literal(self,off,data):
        for i,r in enumerate((0,3,4,5)):
            self.take(0x79,2,1,off+8*i)
            if self.cached!=data:
                word=int.from_bytes(data[8*i:8*i+8],'little')
                if word < 2 ** 31:
                    self.take(0xb7, r, imm=word)
                else:
                    self.take(0x18,r,imm=word)
                    self.take(0,imm=word>>32)
            self.branch(0x5d,2,s=r)
        self.cached=data

    def compare(self,reg,offset,other,delta):
        for j in range(0,32,8):
            self.take(0x79,2,reg,offset+j)
            self.take(0x79,3,other,delta+j)
            self.branch(0x5d,2,s=3)

    def loader(self):
        # Aligned variable record stride. Valid serialized lengths cannot
        # overflow the 64-bit cursor within the loader input region.
        size=z.FreshInt('length')
        stride=size+10343
        self.m.prove(z.Implies(z.And(size>=0,size<2**32),
                     stride-stride%8==10336+8*((size+7)/8)),'aligned ABI stride')
        t=self.take
        t(0x79,2,1)
        self.branch(0x55,2,len(self.p.accounts))
        t(7,1,imm=8)
        for i,(name,a) in enumerate(self.p.accounts.items()):
            # First record cannot be a duplicate in the aligned loader ABI.
            if i or self.m.code[self.pc][0]==0x71:self.byte(0,255)
            if i<4:
                t(0xbf,6+i,1)
                self.m.reg[6+i]=(name,0)
            else:
                slot=-24-8*(i-4)
                self.m.mem.pop(('stack',slot),None)
                if self.m.code[self.pc][0]==0x7b:
                    t(0x7b,10,1,slot)
                    self.m.mem['stack',slot]=(8,(name,0))
            if 'signer' in a.flags:self.byte(1,1)
            if 'mut' in a.flags:self.byte(2,1)
            if 'clockvar' in a.flags:
                self.literal(8, address('SysvarC1ock11111111111111111111111111111111'))
            if a.target:
                self.literal(8,a.target)
                self.byte(3,1)
            t(0x79,2,1,80)
            if a.size is not None:
                self.branch(0x55,2,a.size)
                if 'token' in a.flags:
                    self.literal(40,address(SPL))
                    self.token_state(a)
                t(7,1,imm=10336+8*((a.size+7)//8))
            else:
                mint='mint2022' in a.flags
                if mint or 'token2022' in a.flags:
                    base=82 if mint else 165
                    self.branch(0xa5,2,base)
                    self.branch(0x15,2,355)
                    self.literal(40,address(SPL22))
                    if mint:self.byte(133,1)
                    else:self.token_state(a)
                    t(0x79,2,1,80)
                    self.branch(0x15,2,base,target=self.pc+(5 if mint else 4))
                    if mint:self.branch(0xa5,2,166)
                    self.byte(253,1 if mint else 2)
                    t(0x79,2,1,80)
                t(7,2,imm=10343)
                t(0x57,2,imm=-8)
                t(0xf,1,2)
        t(0x79,2,1)
        self.branch(0x55,2,self.p.input_size)
        t(7,1,imm=8)
        t(0x7b,10,1,-8)
        t(7,1,imm=self.p.input_size)
        t(0x7b,10,1,-16)
        for i,a in enumerate(self.p.accounts.values()):
            if 'owned' in a.flags:
                check(i<4,'unsupported owner spill')
                self.compare(6+i,40,1,0)

    def pointer(self,r,base,offset):
        self.take(0xbf,r,base)
        self.take(7,r,imm=offset)

    def stack_word(self,slot,data):
        value=int.from_bytes(data,'little')
        if value<2**31:self.take(0x7a,10,off=slot,imm=value)
        else:
            self.take(0x18,2,imm=value)
            self.take(0,imm=value>>32)
            self.take(0x7b,10,2,slot)

    def pda(self):
        check(len(self.p.pdas)==1,'expected one signer derivation')
        _,name,seeds=self.p.pdas[0]
        n = len(seeds)
        check(n in (2, 3), 'unsupported signer seeds')
        check(isinstance(seeds[0], ast.Constant) and isinstance(seeds[0].value, str), 'unsupported signer layout')
        seed=seeds[0].value.encode()
        names=list(self.p.accounts)
        keys = []
        for s in seeds[1:]:
            check(isinstance(s, ast.Attribute) and s.attr == 'key' and isinstance(s.value, ast.Name), 'invalid seed format')
            keys.append(names.index(s.value.id))
        vault=names.index(name)
        check(vault < 4 and all(index < 4 for index in keys) and 1 <= len(seed) <= 8, 'unsupported signer layout')
        desc = -16 - 8 * max(0, len(names) - 4) - 16 * (n + 3)
        bump=desc-8
        literal=bump-8
        found=literal-32
        marker=found-24
        check(self.m.c.signed == {name: (desc, n + 1, bump)}, 'unexpected signer map')
        self.m.protected.append((literal,literal+8))
        t=self.take
        self.stack_word(literal,seed)
        def item(offset,base,delta,size):
            self.pointer(2,base,delta)
            t(0x7b,10,2,desc+offset)
            t(0x7a,10,off=desc+offset+8,imm=size)
        item(0,10,literal,len(seed))
        for i, key in enumerate(keys, start=1):
            item(i * 16, key + 6, 8, 32)
        domain=b'ProgramDerivedAddress'
        for i in range(0,len(domain),8):self.stack_word(marker+i,domain[i:i+8])
        item(16 * n, 10, bump, 1)
        t(0x79,2,10,-16)
        t(0x7b, 10, 2, desc + 16 * (n + 1))
        t(0x7a, 10, off=desc + 16 * (n + 1) + 8, imm=32)
        item(16 * (n + 2), 10, marker, len(domain))
        done=self.end-13
        for candidate in (255,254,253):
            t(0x7a,10,off=bump,imm=candidate)
            retry=self.pc
            self.pointer(1,10,desc)
            t(0xb7, 2, imm=n + 3)
            self.pointer(3,10,found)
            t(0x85,imm=SHA256)
            self.branch(0x55,0)
            t(0xb7,1)
            self.pointer(2,10,found)
            self.pointer(3,10,bump+1)
            t(0x85,imm=CURVE_POINT)
            self.branch(0x15,0,1,target=done)
            self.branch(0x55,0)
        t(0x71,2,10,bump)
        t(0x17,2,imm=1)
        t(0x73,10,2,bump)
        self.branch(0x55,2,target=retry)
        self.pointer(1,10,desc)
        t(0xb7, 2, imm=n)
        t(0x79,3,10,-16)
        self.pointer(4,10,found)
        self.pointer(5,10,bump)
        t(0x85,imm=FIND_PDA)
        self.branch(0x55,0)
        check(self.pc==done,'wrong PDA convergence')
        self.compare(6+vault,8,10,found)
        # Inductive step for the decoded descending scan. tail is the
        # greatest successful lower bump, or -1 when none succeeds.
        b,tail,witness=[z.FreshInt(k) for k in ('candidate','tail','valid')]
        valid=z.FreshBool('off_curve')
        chosen=z.If(valid,b,tail)
        step=z.And(b>=1,b<=255,tail>=-1,tail<b)
        other=z.Or(z.And(valid,witness==b),z.And(witness>=0,witness<=tail))
        self.m.prove(z.Implies(step,z.And((b-1)%256==b-1,
                     z.Implies(other,chosen>=witness),
                     z.Implies(chosen==b,valid),
                     (chosen<0)==z.And(z.Not(valid),tail==-1))),
                     'descending bump search')

    def validate(self):
        self.loader()
        if self.p.pdas:self.pda()
        self.take(0x79,0,10,-8)
        check(self.pc==self.end,'unvalidated entry instructions')
