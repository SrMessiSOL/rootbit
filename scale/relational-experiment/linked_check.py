"""Independent check of proof-guided code generation on frozen ELF bytes.

For this experiment a single conditional and its private dead error return
can be removed. Reconstruct that deletion in memory, compare exact bytes,
and separately prove the taken edge UNSAT from the original binary.
No reliance on compiler IR, proof log, or symbolic source assumptions.
"""
from pathlib import Path
import hashlib,gzip,json,struct
import z3
from elf_contract import Image,Machine,MergedState,JCC,number,MASK,as_word,verify
ROOT=Path(__file__).resolve().parent; E=ROOT/'evidence'
def sha(raw):return hashlib.sha256(raw).hexdigest()
def f(region,offset,account=None,width=8):
    d=dict(region=region,offset=offset,width=width)
    if account is not None:d['account']=account
    return d
def p(name,terms,op='==',constant=0):return dict(name=name,terms=terms,op=op,constant=constant)
def acc(name,size):return dict(name=name,bytes=size,writable=True)
def contracts():
    refund=dict(version=2,accounts=[acc('result',16)],instruction_bytes=24,
        fields=dict(original=f('input',0),grant=f('input',8),refund=f('input',16),
                    restored=f('after',0,'result'),outstanding=f('after',8,'result'),signer=f('meta',1,'result',1)),
        properties=[p('partition conserved',dict(restored=1,outstanding=1,original=-1)),
                    p('restored exact',dict(restored=1,original=-1,grant=1,refund=-1)),
                    p('outstanding exact',dict(outstanding=1,grant=-1,refund=1)),
                    p('source signed',dict(signer=1),constant=1)])
    move=dict(version=2,accounts=[acc('source',8),acc('destination',8)],instruction_bytes=16,
        fields=dict(amount=f('input',0),cap=f('input',8),src_before=f('before',0,'source'),dst_before=f('before',0,'destination'),
                    src_after=f('after',0,'source'),dst_after=f('after',0,'destination'),signer=f('meta',1,'source',1)),
        properties=[p('conservation',dict(src_after=1,dst_after=1,src_before=-1,dst_before=-1)),
                    p('debit exact',dict(src_before=1,src_after=-1,amount=-1)),
                    p('credit exact',dict(dst_after=1,dst_before=-1,amount=-1)),
                    p('total under cap',dict(src_after=1,dst_after=1,cap=-1),'<='),
                    p('source signed',dict(signer=1),constant=1)])
    return {'refund':refund,'move':move}

def reconstruct(raw,branch):
    image=Image(raw)
    if image.leaves:return None
    i=image.instructions[branch]
    dest=branch+1+i.off
    first=image.instructions.get(dest);last=image.instructions.get(dest+1)
    if first is None or last is None or (first.op,first.d,first.s,first.off)!=(0xb7,0,0,0) or last.op!=0x95:return None
    if dest<=branch+1:return None
    removed={branch,dest,dest+1}
    mapping={};pos=0
    for pc,i in image.instructions.items():
        if pc not in removed:
            mapping[pc]=pos;pos+=i.size
    # Refuse deletion if a surviving control path enters either removed
    # error instruction, or jumps directly into the removed guard.
    code=bytearray()
    for pc,i in image.instructions.items():
        if pc in removed:continue
        row=bytearray(raw[120+8*pc:120+8*(pc+i.size)])
        if i.op==0x05 or i.op&~8 in JCC:
            target=pc+1+i.off
            if target not in mapping:return None
            struct.pack_into('<h',row,2,mapping[target]-mapping[pc]-1)
        if i.op!=0x95 and i.op!=0x05 and pc+i.size in (dest,dest+1):
            return None
        code+=row
    header=bytearray(raw[:120]);struct.pack_into('<QQ',header,96,len(code),len(code))
    return bytes(header+code)

def canonical_code_view(raw):
    """Interpret the exact v3 executable LOAD bytes of a stripped ELF.

    Accept only a single executable segment at the entry address, optional
    disjoint read-only segments and null PHDRs; no dynamic table, relocations,
    writable segment or section metadata. The scalar checker makes no
    accesses to rodata or arbitrary addresses. This constructs a parser
    view, NOT a deployed program, and preserves all instruction bytes.
    """
    h=struct.unpack_from('<16sHHIQQQIHHHHHH',raw)
    ident,typ,mach,ver,entry,phoff,shoff,flags,eh,ph,num,sh,shnum,shstr=h
    assert ident[:7]==b'\x7fELF\x02\x01\x01' and ident[7:]==bytes(9)
    assert (typ,mach,ver,entry,phoff,shoff,flags,eh,ph,sh,shnum,shstr)==(3,247,1,0x100000000,64,0,3,64,56,0,0,0)
    assert 1<=num<=4 and 64+56*num<=len(raw)
    regions=[];files=[];code=None
    for idx in range(num):
        t,perm,off,addr,phys,size,mem,align=struct.unpack_from('<IIQQQQQQ',raw,64+idx*56)
        if t==0:
            assert (perm,off,addr,phys,size,mem,align)==(0,0,0,0,0,0,0)
            continue
        assert t==1 and perm in (1,4) and addr==phys and size==mem and size>0 and align==8
        assert off>=64+56*num and off%8==addr%8==0 and off+size<=len(raw)
        assert all(addr+size<=lo or addr>=hi for lo,hi in regions)
        assert all(off+size<=lo or off>=hi for lo,hi in files)
        regions.append((addr,addr+size));files.append((off,off+size))
        if perm==1:
            assert code is None and addr==entry and size%8==0
            code=raw[off:off+size]
    assert code is not None
    ident=raw[:16]
    return (struct.pack('<16sHHIQQQIHHHHHH',ident,3,247,1,entry,64,0,3,64,56,1,0,0,0)+
            struct.pack('<IIQQQQQQ',1,1,120,entry,entry,len(code),len(code),8)+code)

def prove_edge(raw,c,pc):
    m=Machine(Image(raw),c,timeout_ms=30000)
    pending={0:MergedState(m)}
    for current in m.image.order:
        if current not in pending:continue
        state=pending.pop(current)
        if current==pc:
            i=m.image.instructions[pc]
            assert i.op&~8 in JCC
            rhs=state.reg[i.s] if i.op&8 else number(i.imm&MASK)
            cond=m.cmp(i.op&~8,state.reg[i.d],rhs)
            solver=z3.Solver();solver.set(timeout=30000);solver.add(*m.definitions,*state.conditions,cond)
            assert solver.check()==z3.unsat
            return solver.to_smt2()
        kind,children=m.advance(state)
        if kind=='exit':continue
        for child in children:
            if child.pc in pending:pending[child.pc].merge(child)
            else:pending[child.pc]=child
    raise AssertionError('candidate removed guard not reached by analysis')

def main():
    if not __debug__:
        raise SystemExit('Evidence requires Python assertions. Run without -O.')
    reports={};queries=[]
    for n,c in contracts().items():
        if json.loads((ROOT/f'{n}.contract.json').read_text(encoding='utf-8'))!=c:
            raise ValueError(f'Checked-in contract does not match the declared {n} obligations')
        baseline=(E/f'{n}-rootbit-baseline.so').read_bytes()
        candidate=(E/f'{n}-rootbit-proof.so').read_bytes()
        im=Image(baseline)
        options=[pc for pc,i in im.instructions.items() if i.op&~8 in JCC and reconstruct(baseline,pc)==candidate]
        assert len(options)==1,(n,options)
        branch=options[0]
        smt=prove_edge(baseline,c,branch)
        queries.append(dict(name=n,kind='original ELF unreachable taken edge',pc=branch,smt2=smt,sha256=sha(smt.encode())))
        report=dict(baseline_sha256=sha(baseline),candidate_sha256=sha(candidate),removed_guard_pc=branch,exact_reconstruction=True,
                    removed_bytes=len(baseline)-len(candidate),taken_edge='unsat',profiles={})
        for prof in ('rootbit-baseline','rootbit-proof','rust-checked','rust-proved','lean-checked','lean-proved'):
            raw=(E/f'{n}-{prof}.so').read_bytes();qs=[]
            view=canonical_code_view(raw)
            result=verify(view,c,merged=True,timeout_ms=30000,queries=qs)
            result['analysis_view_sha256']=result['elf_sha256']
            result['elf_sha256']=sha(raw)
            result['elf_bytes']=len(raw)
            result['executable_sha256']=sha(view[120:])
            result['executable_bytes']=len(view)-120
            report['profiles'][prof]=result
            if result['status']!='proved_in_model' or not qs:
                raise ValueError((n,prof,result))
            queries.extend(dict(name=n,profile=prof,kind='ELF postcondition',**q) for q in qs)
            print(n,prof,result['status'],result.get('reason',''),flush=True)
        reports[n]=report
        print(n,'exact three-instruction deletion, taken edge UNSAT',flush=True)
    # Check the emitted-source proof obligations too, with fresh solvers.
    for n in contracts():
        d=json.loads((E/f'{n}-rootbit-proof.json').read_text())
        if not d['proofs']:
            raise ValueError(f'No compiler arithmetic implication for {n}')
        for q in d['proofs']:
            queries.append(dict(name=n,kind='compiler arithmetic implication',smt2=q['smt2'],sha256=sha(q['smt2'].encode())))
    for q in queries:
        assert sha(q['smt2'].encode())==q['sha256']
        solver=z3.Solver();solver.set(timeout=30000);solver.from_string(q['smt2'])
        assert solver.check()==z3.unsat,(q['name'],q['kind'])
    reports['queries_rechecked']=len(queries)
    (E/'linked_check.json').write_text(json.dumps(reports,indent=2)+'\n')
    with (E/'linked_queries.json.gz').open('wb') as dest:
        with gzip.GzipFile(filename='',mode='wb',fileobj=dest,mtime=0) as f:
            f.write(json.dumps(queries,separators=(',',':')).encode())
    print('Independent SMT queries re-run:',len(queries),flush=True)
if __name__=='__main__':main()
