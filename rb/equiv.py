"""Translation validation for settlement and fixed scalar kernels in linked ELF."""
import ast
import hashlib
import struct
import operator
import z3 as z
from .language import Program, check, expression, SIZES
from .compiler import Compiler
from .verify import State, COMPARE, VerificationError
from .sbpf import LOAD, STORE, JUMPS, INVOKE, elf

MOD=2**64
READ={v:k for k,v in LOAD.items()}
WRITE={v:k for k,v in STORE.items()}
CMP={JUMPS[k]:f for k,f in zip(('==','!=','>','>=','<','<='),
                              (operator.eq,operator.ne,operator.gt,operator.ge,operator.lt,operator.le))}

class Reference(State):
    """Use mathematical integer division directly, with explicit domain checks."""
    def value(self,node,spec=False,old=False):
        if not spec and isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Div,ast.Mod)):
            x,y=self.value(node.left),self.value(node.right)
            self.conditions.append(y>0)
            return self.bounded(x/y if isinstance(node.op,ast.Div) else x%y)
        return super().value(node,spec,old)


def ptr(p,off=0):
    check(isinstance(p,tuple),'expected pointer')
    return p[0],p[1]+off


class Machine:
    def __init__(self,c,binary,ref):
        check(len(binary)%8==0 and binary==elf(binary[120:]),'unsupported ELF')
        self.code=list(struct.iter_unpack('<BBhi',binary[120:]))
        self.reg={10:('stack',0),0:('inputs',0)}
        self.mem={}
        self.fields={}
        self.keys={}
        check(not {'stack','inputs','abi'}.intersection(c.p.accounts),'reserved proof address space')
        self.guards=[]
        self.wire_fees={}
        self.calls=[]
        self.c=c
        self.ref=ref
        self.queries=0
        self.line=0
        self.assume=list(ref.conditions)
        for name,(off,kind) in c.p.inputs.items():
            self.mem['inputs',off]=(SIZES[kind],ref.initial[name])
        self.mem['stack',c.in_data]=(8,('inputs',0))
        for k,a in c.p.accounts.items():
            if a.reg is not None:self.reg[a.reg]=(k,0)
            else:self.mem['stack',a.slot]=(8,(k,0))
            for field,(off,kind) in dict(a.fields,key=(8,'pubkey'),owner=(40,'pubkey')).items():
                if kind=='pubkey':
                    words=[z.Int(f'word.{k}.{field}.{i}') for i in range(4)]
                    self.keys[k+'.'+field]=words
                    for i,v in enumerate(words):
                        self.mem[k,off+8*i]=(8,v)
                        self.assume.extend([v>=0,v<MOD])
                    continue
                name=k+'.'+field
                self.fields[k,off]=name
                self.mem[k,off]=(SIZES[kind],ref.initial[name])
            self.mem[k,80]=(8,a.size if a.size is not None else z.Int('size.'+k))
            self.mem[k,1]=(4,z.Int('flags.'+k))
        self.next_record={}
        records=list(ref.p.accounts.items())
        for (name,a),(next_name,_) in zip(records,records[1:]):
            if a.size is not None:
                self.next_record[name]=(next_name,88+10240+8+8*((a.size+7)//8))
        self.protected=[]
        for desc,count,bump in c.signed.values():
            self.mem['stack',desc+16*(count-1)]=(8,('stack',bump))
            self.mem['stack',desc+16*(count-1)+8]=(8,1)
            self.protected.extend([(desc,desc+16*(count-1)),(bump,bump+1)])

    def fixed_entry(self,end):
        """Run from PC zero for fixed data accounts on a well-formed ABI."""
        p=self.ref.p
        if (p.pdas or not 1<len(p.accounts)<=4 or
                any(a.size is None or a.flags-{'mut','owned','signer'} for a in p.accounts.values())):
            return False
        self.reg={1:('abi',0),10:('stack',0)}
        self.mem.pop(('stack',self.c.in_data))
        self.mem['abi',0]=(8,z.Int('account_count'))
        guards=[self.mem['abi',0][1]==len(p.accounts)]
        self.layout={}
        pos=8
        pid=[z.Int('pid.'+str(i)) for i in range(4)]
        for index,(name,a) in enumerate(p.accounts.items()):
            self.layout[pos]=name
            self.mem[name,0]=(1,255 if not index else z.Int('marker.'+name))
            guards.append(self.mem[name,0][1]==255)
            for off,flag in [(1,'signer'),(2,'mut')]:
                bit=z.Int(flag+'.'+name)
                self.mem[name,off]=(1,bit)
                if flag in a.flags:guards.append(bit==1)
            length=z.Int('length.'+name)
            self.mem[name,80]=(8,length)
            guards.append(length==a.size)
            if 'owned' in a.flags:
                guards.extend(x==y for x,y in zip(self.keys[name+'.owner'],pid))
            pos+=10336+8*((a.size+7)//8)
        self.mem['abi',pos]=(8,z.Int('input_length'))
        guards.append(self.mem['abi',pos][1]==p.input_size)
        self.layout[pos+8]='inputs'
        for i,v in enumerate(pid):self.mem['inputs',p.input_size+8*i]=(8,v)
        self.execute(0,end,['entry'])
        self.prove(z.And(*self.guards)==z.And(*guards),'ABI validation')
        self.assume.extend(guards)
        for loc,key in self.fields.items():
            self.prove(self.mem[loc][1]==self.ref.env[key],'entry state '+key)
        return True

    def resolve(self,p):
        name,offset=p
        if name=='abi':
            if p in self.mem:return p
            for base,k in reversed(list(self.layout.items())):
                if offset>=base:return (k,offset-base)
        while name in self.next_record:
            successor,stride=self.next_record[name]
            if offset<stride:break
            name,offset=successor,offset-stride
        return name,offset

    def prove(self,goal,label):
        goal=z.simplify(z.BoolVal(goal) if isinstance(goal,bool) else goal)
        if z.is_true(goal):return
        s=z.Solver()
        s.set(timeout=5000)
        s.add(*self.assume,z.Not(goal))
        self.queries+=1
        result=s.check()
        if result==z.sat:
            model=s.model()
            raise VerificationError(dict(status='counterexample',line=self.line,check=label,
                  inputs={k:str(model[v]) for k,v in self.ref.initial.items() if model[v] is not None}))
        check(result==z.unsat,'inconclusive '+label+' at '+str(self.line))

    def read(self,p,off=0,width=8):
        loc=self.resolve(ptr(p,off))
        check(loc in self.mem and self.mem[loc][0]==width,'unknown or partial read '+str(loc))
        return self.mem[loc][1]

    def write(self,p,off,width,val):
        loc=self.resolve(ptr(p,off))
        if loc[0]=='stack':
            check(all(loc[1]+width<=lo or loc[1]>=hi for lo,hi in self.protected),'signer seed overwrite')
            check(-4096<=loc[1]<=-width,'stack bounds')
            for key,(w,_) in list(self.mem.items()):
                if key[0]=='stack' and key[1]<loc[1]+width and loc[1]<key[1]+w:
                    del self.mem[key]
        else:
            check(loc in self.fields and self.mem[loc][0]==width and not isinstance(val,tuple),
                  'unexpected nonlocal write')
        if width<8:val=val%(1<<(8*width))
        self.mem[loc]=(width,val)

    def invoke(self,row):
        check(row[0]=='invoke' and not self.calls,'unexpected syscall')
        node=row[1]

        target,metas,data=node.args
        ix,infos,n,seeds,count=[self.reg[i] for i in range(1,6)]
        get=self.read
        def eq(x,y):
            if isinstance(x,tuple) or isinstance(y,tuple):
                check(isinstance(x,tuple) and isinstance(y,tuple) and self.resolve(x)==self.resolve(y),'CPI address mismatch')
            else:self.prove(x==y,'CPI argument')
        eq(get(ix),(target.id,8))
        eq(n,len(metas.elts))
        eq(get(ix,16),len(metas.elts))
        raw=get(ix,24)
        offset=0
        values=[]
        for arg in data.elts:
            check(arg.func.id in ('u8','u64') and isinstance(arg.args[0],(ast.Name,ast.Attribute,ast.Constant)),
                  'binary proof requires scalar token arguments')
            width=SIZES[arg.func.id]
            actual=get(raw,offset,width)
            eq(actual,self.ref.value(arg.args[0]))
            values.append(actual)
            offset+=width
        eq(get(ix,32),offset)
        for i,m in enumerate(metas.elts):
            k=m.args[0].id
            meta=ptr(get(ix,8),16*i)
            info=ptr(infos,56*i)
            eq(get(meta),(k,8))
            eq(get(meta,8),{'sign':256,'write':1,'read':0}[m.func.id])
            for off,delta in [(0,8),(8,72),(24,88),(32,40)]:
                eq(get(info,off),(k,delta))
            eq(get(info,16),get((k,80)))
            eq(get(info,40),MOD-1)
            width=self.mem[ptr(info,48)][0]
            check(width in (4,8),'invalid flags')
            eq(get(info,48,width)%2**24,get((k,1),0,4)%2**24)
        if k in self.c.signed:
            desc,length,bump=self.c.signed[k]
            eq(count,1)
            eq(get(seeds),('stack',desc))
            eq(get(seeds,8),length)
            eq(get(('stack',desc),16*(length-1)),('stack',bump))
            eq(get(('stack',desc),16*(length-1)+8),1)
        else:eq(count,0)
        # Check the IR effect model against the matched wire payload.
        before=len(self.ref.conditions)
        self.ref.transfer(node)
        self.assume.extend(self.ref.conditions[before:])
        op=self.ref.calls[-1]['operation']
        keys=[m.args[0].id for m in metas.elts]
        if op in ('mint_to_checked','burn_checked'):
            mint,wallet=keys[:2] if op=='mint_to_checked' else keys[1::-1]
            delta=values[1] if op=='mint_to_checked' else -values[1]
            changes=[(mint,124,delta),(wallet,152,delta)]
        else:
            fee=op=='transfer_fee_checked'
            amount=values[2 if fee else 1]
            if fee:
                destination=keys[-2]
                total=self.wire_fees.get(destination,0)+values[4]
                self.prove(total==self.ref.withheld[destination],'cumulative fee on CPI wire')
                self.wire_fees[destination]=total
            changes=[(keys[0],152,-amount),(keys[-2],152,amount-(values[4] if fee else 0))]
        for key,offset,delta in changes:
            self.mem[key,offset]=(8,self.mem[key,offset][1]+delta)
        self.calls.append(k)
        for r in range(1,6):self.reg.pop(r,None)
        self.reg[0]=z.IntVal(0)  # conditional on successful token syscall

    def rejection(self,target,end):
        check(target>=end and target+1<len(self.code) and self.code[target][:3]==(0xb7,0,0)
              and self.code[target][3]!=0 and self.code[target+1]==(0x95,0,0,0),'non-rejection jump')

    def wide_constant(self,pc,end):
        """Decode both slots inside this region. Each immediate is a raw word."""
        _,ds,off,low=self.code[pc]
        check(ds<=9 and off==0 and pc+1<end and self.code[pc+1][:3]==(0,0,0),
              'invalid wide constant')
        return (low & 0xffffffff) | ((self.code[pc+1][3] & 0xffffffff)<<32)

    def identities(self,rows,start,end):
        """Check the conjunction of guards, allowing shared-key scheduling."""
        expected=[]
        for line,row in rows:
            test=row[1]
            x,y=ast.unparse(test.left),ast.unparse(test.comparators[0])
            if x in self.keys or y in self.keys:
                check(x in self.keys and y in self.keys and isinstance(test.ops[0],(ast.Eq,ast.NotEq)),
                      'unsupported key comparison')
                equal=z.And(*[a==b for a,b in zip(self.keys[x],self.keys[y])])
                expected.append(equal if isinstance(test.ops[0],ast.Eq) else z.Not(equal))
            else:
                check(all(not isinstance(t,(ast.Call,ast.BinOp)) for t in ast.walk(test)),
                      'complex guard before key comparison')
                expected.append(self.ref.comparison(test))
        any_word=[]
        guards=[]
        pc=start
        while pc<end:
            op,ds,off,imm=self.code[pc]
            d,s=ds&15,ds>>4
            r=self.reg
            if op in READ:
                check(d in (2,3,4,5) and (not any_word or d in (2,3)),'guard scratch register')
                r[d]=self.read(r[s],off,READ[op])
            elif op==0x7b:
                # Scalar comparisons can spill their left operand before an
                # lddw. Keep stores out of key joins and account memory.
                check(not any_word and (d,s,imm)==(10,2,0) and off%8==0
                      and pc+3<end and self.code[pc+1][:2]==(0x18,2)
                      and self.code[pc+3]==(0x79,0xa3,off,0)
                      and not isinstance(r[2],tuple),'unexpected guard spill')
                self.write(r[10],off,8,r[2])
            elif op==0x18:
                check(not any_word and d in (2,3),'guard scratch register')
                r[d]=self.wide_constant(pc,end)
                pc+=1
            elif op==5 and pc==end-1 and any_word:
                self.rejection(pc+1+off,end)
                guards.append(z.Or(*any_word))
                any_word=[]
                r.pop(2,None)
                r.pop(3,None)
            else:
                check(op&~8 in CMP,'unsupported guard opcode')
                cond=CMP[op&~8](r[d],r[s] if op&8 else imm%MOD)
                if pc+1+off==end:
                    check(op==0x5d,'unsupported guard join')
                    any_word.append(cond)
                else:
                    check(not any_word,'nested guard')
                    self.rejection(pc+1+off,end)
                    guards.append(z.Not(cond))
            pc+=1
        check(not any_word,'incomplete key comparison')
        self.prove(z.And(*guards)==z.And(*expected),'identity guards')
        self.assume.extend(expected)

    def execute(self,start,end,row):
        r=self.reg
        pc=start
        self.calls=[]
        self.guards=[]
        while pc<end:
            op,ds,off,imm=self.code[pc]
            d,s=ds&15,ds>>4
            pc+=1
            if op in READ:r[d]=self.read(r[s],off,READ[op])
            elif op in WRITE:self.write(r[d],off,WRITE[op],r[s])
            elif op in (0x72,0x7a):self.write(r[d],off,1 if op==0x72 else 8,imm%MOD)
            elif op==0xbf:r[d]=r[s]
            elif op==0xb7:r[d]=imm%MOD
            elif op==0x18:
                r[d]=self.wide_constant(pc-1,end)
                pc+=1
            elif op==0x85 and imm%2**32==INVOKE:self.invoke(row)
            elif op&~8 in CMP:
                target=pc+off
                self.rejection(target,end)
                cond=CMP[op&~8](r[d],r[s] if op&8 else imm%MOD)
                self.guards.append(z.Not(cond))
            else:
                rhs=r[s] if op&8 else imm
                kind=op&~8
                check(kind in (7,23,39,55,151,87),'unsupported opcode '+hex(op))
                if isinstance(r[d],tuple):
                    check(kind in (7,23) and isinstance(rhs,int),'nonconstant pointer')
                    r[d]=ptr(r[d],rhs if kind==7 else -rhs)
                    continue
                a,b=r[d],rhs%MOD
                if kind in (55,151):
                    self.prove(z.Implies(z.And(*self.guards),b!=0),'defined divisor')
                    a=z.IntVal(a) if isinstance(a,int) else a
                    v=a/b if kind==55 else a%b
                elif kind==87:
                    check(isinstance(b,int) and b==0xffffff,'unsupported mask')
                    v=a%2**24
                else:
                    v={7:operator.add,23:operator.sub,39:operator.mul}[kind](a,b)
                    v=v%MOD
                r[d]=v
        check(len(self.calls)==int(row[0]=='invoke'),'missing CPI')


def validate(blob,c,binary):
    p=Program(blob)
    if c.fixed:
        from .branches import validate as branch_validate
        return branch_validate(p,binary)
    check(not c.fixed and c.reg_input and not p.functions,'expected multi-account scalar kernel with inputs')
    rows=p.body[:-1]
    check(all(w[0] not in ('if','else','end','var','close') for _,w in rows),'straight-line kernels only')
    # Shared-key scheduling can interleave two adjacent require statements.
    ref=Reference(p)
    first=0
    for i,(_,w) in enumerate(rows):
        if w[0]!='require':break
        if any(ref.types.get(ast.unparse(t))=='pubkey' for t in ast.walk(w[1]) if isinstance(t,ast.Attribute)):
            first=i+1
    check(first<len(rows),'empty kernel')
    machine=Machine(c,binary,ref)
    sections=c.sections[-len(rows)-1:]
    entry=machine.fixed_entry(sections[0][1])
    if not entry:
        from .entry import Entry
        Entry(machine,sections[0][1]).validate()
    if first:
        machine.line=rows[0][0]
        machine.identities(rows[:first],sections[0][1],sections[first][1])
    for i,(line,w) in enumerate(rows[first:],first):
        machine.line=line
        check(sections[i][0].startswith(f'line {line} '),'source map mismatch')
        start,end=sections[i][1],sections[i+1][1]
        check(0<=start<=end<=len(machine.code),'range')
        machine.execute(start,end,w)
        before=len(ref.conditions)
        if w[0] not in ('invoke','prove'):ref.step(w,line)
        domain=z.And(*ref.conditions[before:])
        machine.prove(z.And(*machine.guards)==domain,'accept/reject')
        machine.assume.extend(ref.conditions[before:])
        for loc,key in machine.fields.items():
            machine.prove(machine.mem[loc][1]==ref.env[key],'state '+key)
    stop=sections[-1][1]
    check(machine.code[stop:stop+2]==[(0xb7,0,0,0),(0x95,0,0,0)],'missing success return')
    s=z.Solver()
    s.set(timeout=5000)
    s.add(*machine.assume)
    check(s.check()==z.sat,'no feasible kernel or solver timeout')
    # Independently reconstruct net effects from machine memory and payloads.
    accounts=[n for n,a in p.accounts.items() if a.flags & {'token','token2022'}]
    mints=[n for n,a in p.accounts.items() if 'mint2022' in a.flags]
    accounting=[]
    if ref.calls:
        for account in accounts:
            mint=ref.initial[account+'.mint']
            net=sum(z.If(ref.initial[n+'.mint']==mint,
                         machine.mem[n,152][1]-ref.initial[n+'.balance']+
                         machine.wire_fees.get(n,0),0) for n in accounts)
            delta=sum(z.If(ref.initial[n+'.key']==mint,
                           machine.mem[n,124][1]-ref.initial[n+'.supply'],0)
                      for n in mints)
            machine.prove(net==delta,'machine balance and withheld fee by mint')
            accounting.append(account)
    return dict(status='proved',token_balance_checks=accounting,first_line=rows[0][0],start_pc=0,includes_entry=True,body_pc=sections[0][1],
                entry_method='symbolic' if entry else 'instruction grammar',
                pda_sequence_checked=bool(p.pdas),
                end_pc_exclusive=stop+2,solver_queries=machine.queries,
                elf_sha256=hashlib.sha256(binary).hexdigest())


def compare(blob,c,binary):
    base=Compiler(Program(blob))
    base.late=False
    original,_=base.build(verify_all=True)
    try:
        before=validate(blob,base,original)
        after=validate(blob,c,binary)
        assumptions=['Well-formed Solana ABI, non-aliased records, first account cannot be a duplicate',
                     'Excludes error numbers, padding and unobserved stack values']
        if c.p.pdas:
            assumptions.append('Solana SHA, curve validation and canonical PDA syscall contracts')
        if any(w[0]=='invoke' for _,w in c.p.body):
            assumptions.append('Successful standard token operations, stable addresses, no hooks or unmodeled extensions')
        return dict(scope='Valid fixed account ABI, branch acceptance and scalar state' if c.fixed else 'Entry validation, straight-line guards, scalar state and supported token CPI descriptors',
                    assumptions=assumptions,before=before,after=after)
    except (KeyError,IndexError,TypeError,AttributeError) as e:
        raise ValueError('unsupported machine state '+str(e)) from e
