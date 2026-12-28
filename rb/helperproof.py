"""Translation validation of the finance ELF's register-only arithmetic routines.

Offsets are relative to the linked ratio entry. If the lowering changes, these
cut points must be reviewed. No memory, indirect jumps or syscalls are allowed.
"""
import hashlib
import struct
import z3 as z
from .branches import word, compare, summary
import operator
math={"+":operator.add,"-":operator.sub,"*":operator.mul,"/":z.UDiv,"%":z.URem,"&":operator.and_}
from .sbpf import ALU,JUMPS,elf
from .language import check
from .wideproof import prove as lemmas

B=1<<32
S=10**18
div,mod=z.UDiv,z.URem
lt,ge=z.ULT,z.UGE
alu={v:k for k,v in ALU.items()}
jumps={v:k for k,v in JUMPS.items()}


def link_edge(outgoing, entry):
    """Match a successor's symbolic entry state against the decoded edge."""
    check(entry.keys() <= outgoing.keys(), 'missing live register at cut point')
    # Entry variables are universally quantified. Bind each once so that
    # repeated registers, constants and derived terms must agree as well.
    bindings={}
    for reg,term in entry.items():
        if z.is_const(term) and term.decl().kind()==z.Z3_OP_UNINTERPRETED:
            bindings.setdefault(term,outgoing[reg])
    for reg,term in entry.items():
        instantiated=z.substitute(term,*bindings.items()) if bindings else term
        check(z.is_true(z.simplify(instantiated==outgoing[reg])),
              f'incompatible cut point r{reg}')


def prove(binary,ratio,power):
    from .cutproof import contracts,link
    contracts()
    width=ratio-power
    loop=8-width
    inline=width==39
    scaled=inline or width==29
    if scaled:scaled_proof(binary,power,inline)
    identity=scaled or width in (34,35)
    short=scaled or width in (32,35)
    check((scaled or width in (31,32,34,35)) and elf(binary[120:])==binary,'unexpected arithmetic layout')
    code=list(struct.iter_unpack('<BBhi',binary[120:]))[power:]
    inplace=len(code) in (111+width,114+width)
    upper=7 if inplace else 6
    if inplace:
        code=restore_digit_addresses(code,width)
    fused=len(code)==121+width
    if fused:code=quotient_cuts(code,width)
    if len(code)==151+width:
        code=compact_cuts(code,width)
    check(len(code)==146+width,'unexpected helper size')
    results={}
    def calls(a,b):
        return summary("muldiv",[a,b,word(S)])[0]
    boundaries={}
    edges=[]
    incoming=set()
    nested=0

    def verify(label,src,stops,init,expected):
        # Each expected arm gives its guard, successor and live register map.
        # Guards are matched in both directions by consuming each arm once.
        nonlocal nested
        check(src not in boundaries,'overlapping helper entry')
        boundaries[src]=init.copy()
        if src>=0 and not (fused and src in (0,59)):
            link(src,init,expected)
        pending=[(src,init.copy(),z.BoolVal(True))]
        visits=0
        count=len(expected)
        while pending:
            pc,r,g=pending.pop()
            while True:
                visits+=1
                check(visits<1000 and -width<=pc<146,'invalid helper control flow')
                if inline and pc==loop+12:
                    # Same product lemma as the leaf, specialized to h=k,
                    # l=m. Exact template excludes intervening writes/jumps.
                    b=10**9
                    square=[(191,114,0,0),(151,2,0,b),(55,7,0,b),
                            (191,32,0,0),(47,32,0,0),(55,0,0,b),
                            (47,114,0,0),(15,32,0,0),(15,32,0,0),
                            (55,0,0,b),(47,119,0,0),(15,112,0,0)]
                    check(code[pc+width:pc+width+12]==square,'unexpected square')
                    check(src==loop and z.eq(r[7],init[7]),'unbounded square')
                    r[0]=calls(r[7],r[7])
                    r.pop(2,None)
                    del r[7]
                    pc+=12
                    nested+=1
                    continue
                op,ds,off,k=code[pc+width]
                d,s=ds&15,ds>>4
                if (pc in stops and visits>1) or op==0x95:
                    dest='exit' if op==0x95 else pc
                    if z.is_false(z.simplify(g)):break
                    for index,(test,end,live) in enumerate(expected):
                        if end!=dest:continue
                        if not z.is_true(z.simplify(test==g)):continue
                        for reg,v in live.items():
                            check(z.is_true(z.simplify(r[reg]==v)),f'{label}: incorrect r{reg}')
                        if dest!='exit':
                            incoming.add(dest)
                            edges.append((dest,{i:r[i] for i in live}))
                        expected.pop(index)
                        break
                    else:raise ValueError(f'{label}: unrecognized edge to {dest}: {g}')
                    break
                pc+=1
                base=op&~8
                if op==0x85:
                    check(s==1 and pc+k==(-width-(17 if inline else 18) if scaled else 0) and pc<0,'bad nested call')
                    check(scaled or z.is_true(z.simplify(z.And(r[4]==S,r[5]==0))),'incorrect power scaling')
                    # Only calls on scaled inputs may specialize success.
                    # Their range and product closure are checked in refinement.
                    check(src==loop and all(any(z.eq(v,init[i]) for i in (6,7))
                                            for v in (r[2],r[3])),'unbounded nested input')
                    nested+=1
                    product=calls(r[2],r[3])
                    r={i:v for i,v in r.items() if i>=6}
                    r[0]=product
                    if not inline:r[5]=word(0)
                    continue
                if op==5:
                    pc+=off
                    continue
                if op==0x18:
                    check(code[pc+width][:3]==(0,0,0),'bad constant')
                    r[d]=word((k&0xffffffff)+(code[pc+width][3]<<32))
                    pc+=1
                    continue
                rhs=r[s] if op&8 else word(k)
                if base in jumps:
                    cond=compare[jumps[base]](r[d],rhs)
                    if not z.is_false(z.simplify(cond)):
                        pending.append((pc+off,r.copy(),z.And(g,cond)))
                    if z.is_true(z.simplify(cond)):break
                    g=z.And(g,z.Not(cond))
                elif op==0xbc:
                    check(off==k==0, 'invalid mov32 fields')
                    r[d]=z.ZeroExt(32, z.Extract(31,0,r[s]))
                elif base==0xb7:r[d]=rhs
                elif base in alu:r[d]=math[alu[base]](r[d],rhs)
                else:raise ValueError(f'{label}: unexpected opcode {op}')
        check(not expected,label+': missing edge')
        results[label]=count

    yes=z.BoolVal(True)
    a,b,d,mode,hi,lo=z.BitVecs('a b d mode hi lo',64)
    a0,a1,b0,b1=mod(a,B),div(a,B),mod(b,B),div(b,B)
    p=a0*b0
    t=a1*b0+div(p,B)
    u=a0*b1+mod(t,B)
    if fused:
        cross=a0*b1+t
        arms=[] if inplace else [(d==0,144,{})]
        for cond,carry in [(ge(cross,t),0),(lt(cross,t),B)]:
            arms.append((cond if inplace else z.And(d!=0,cond),28,{0:a*b,2:a1*b1+carry+div(cross,B),
                                              4:d,5:mode,9:word(B)}))
        verify('cross products with carry',0,{28,144},{2:a,3:b,4:d,5:mode},arms)
        product_bounds()
    else:
        verify('partial products',0,{28,144},{2:a,3:b,4:d,5:mode},[
            (d==0,144,{}),(d!=0,28,{0:mod(p,B)+u*B,2:a1*b1+div(t,B)+div(u,B),4:d,5:mode,9:word(B)})])
    def state(h,l):return {2:h,0:l,4:d,9:word(B)}
    new=lo+(d-1)
    verify('rounding and carry',28,{40,144},{**state(hi,lo),5:mode},[
        (mode==0,40,state(hi,lo)),
        (z.And(mode!=0,mode==1,ge(new,d-1)),40,state(hi,new)),
        (z.And(mode!=0,mode==1,lt(new,d-1)),40,state(hi+1,new)),
        (z.And(mode!=0,mode!=1,lo!=0),40,state(hi,lo-1)),
        (z.And(mode!=0,mode!=1,lo==0,hi==0),144,{}),
        (z.And(mode!=0,mode!=1,lo==0,hi!=0),40,state(hi-1,lo-1))])
    top=hi*B+div(lo,B)
    small=div(top,d)*B+div(mod(lo,B)+mod(top,d)*B,d)
    verify('division selection and short quotients',40,{59,142,144},state(hi,lo),[
        (ge(hi,d),144,{}),(z.And(lt(hi,d),hi==0),142,{0:div(lo,d)}),
        (z.And(lt(hi,d),hi!=0,ge(d,B)),59,state(hi,lo)),
        (z.And(lt(hi,d),hi!=0,lt(d,B)),142,{0:small})])
    norm=[]
    def extend(k,x,m,g):
        if k:
            cond=ge(x,word(1<<(64-k)))
            extend(k//2,x,m,z.And(g,cond))
            extend(k//2,x*(1<<k),m*(1<<k),z.And(g,z.Not(cond)))
        else:
            h,l=(hi*m+div(lo,word((1<<64)//m)),lo*m) if m>1 else (hi,lo)
            norm.append((g,94,{0:l,2:h,4:x,6:word(m),9:word(B)}))
    if fused:
        m=div(word(-1),d)
        top=div(lo,B)*m+div(mod(lo,B)*m,B)
        norm=[(m==1,94,{**state(hi,lo),6:m}),
              (m!=1,94,{**state(hi*m+div(top,B),lo*m),4:d*m,6:m})]
        verify('quotient normalization',59,{94},state(hi,lo),norm)
        quotient_bounds()
    else:
        extend(16,d,1,yes)
        verify('32 normalization paths',59,{94},state(hi,lo),norm)
    H,L,R,T,A=z.BitVecs('H L R T A',64)
    verify('limb split',94,{102},state(hi,lo),[(yes,102,{
        3:div(d,B),4:mod(d,B),1:div(d,B)*B,2:hi,6:div(lo,B),0:mod(lo,B),9:word(B)})])
    for first in (True,False):
        q=div(R,H)
        left=mod(R,H)*B+T
        right=q*L
        step=H*B
        adjust=left+step
        borrow=lt(left,right)
        carry=lt(adjust,step)
        again=lt(adjust,right-L)
        arms=[]
        for guard,n in [(z.Not(borrow),0),(z.And(borrow,carry),1),
                        (z.And(borrow,z.Not(carry),z.Not(again)),1),
                        (z.And(borrow,z.Not(carry),again),2)]:
            if first:
                live={1:step,2:left+step*n-(right-L*n),3:H,4:L,upper:(q-n)*B,9:word(B),0:A}
            else:live={0:A+(q-n)}
            arms.append((guard,123 if first else 142,live))
        verify('high digit' if first else 'low digit',102 if first else 123,
               {123 if first else 142},{0:A if first else T,1:step,2:R,3:H,4:L,(6 if first else upper):T if first else A,9:word(B)},arms)
    verify('success',142,set(),{0:A},[(yes,'exit',{0:A,5:word(0)})])
    verify('rejection',144,set(),{},[(yes,'exit',{5:word(1)})])

    init={6:word(S),7:a,8:b,9:word(S)}
    ok=z.ULE(a,S)
    verify('power domain',-width,{loop,-3,144},{2:a,3:b},[
        (z.Not(ok),144,{}),(z.And(ok,z.UGT(b,65535)),144,{}),
        (z.And(ok,z.ULE(b,65535),b==0),-3,{6:word(S)}),
        (z.And(ok,z.ULE(b,65535),b!=0),loop,init)])
    n,x,y=z.BitVecs('remaining factor accumulator',64)
    rest=div(n,2)
    arms=[]
    cases=[((n&1)==0,y),((n&1)!=0,calls(y,x))]
    if identity:
        # The accumulator equal to the fixed-point scale is an exact identity.
        f,q,r=z.Reals("factor quotient residue")
        lemma=z.Solver()
        lemma.add(f>=0,f<=S,q>=0,r>=0,r<S,S*f==q*S+r,
                  z.Or(q<=f-1,q>=f+1,S*f>=2**128))
        check(lemma.check()==z.unsat,'scale identity failed')
        cases[1:]=[(z.And((n&1)!=0,y==S),x),(z.And((n&1)!=0,y!=S),calls(y,x))]
    for test,acc in cases:
        arms.append((z.And(test,rest==0),-3,{6:acc}))
        square=calls(x,x)
        repeat=square!=0 if short else rest!=0
        arms.append((z.And(test,rest!=0,repeat),loop,{6:acc,7:square,8:rest,9:word(S)}))
        if short:
            arms.append((z.And(test,rest!=0,z.Not(repeat)),'exit',{0:square,5:word(0)}))
    if short:
        # On the short edge the factor is zero and at least one exponent
        # bit remains set. Unroll the reference suffix for any accumulator.
        suffix=y
        for i in range(16):
            suffix=z.If(z.Extract(i,i,n)==1,calls(suffix,word(0)),suffix)
        solver=z.SolverFor('QF_BV')
        solver.add(n!=0,z.ULE(n,65535),suffix!=0)
        check(solver.check()==z.unsat,'invalid zero-factor exit')
    verify('power loop step',loop,{loop,-3},{6:y,7:x,8:n,9:word(S)},arms)
    verify('power return',-3,set(),{6:y},[(yes,'exit',{0:y,5:word(0)})])
    check(set(boundaries)==incoming|{-width,0} and nested==(4 if identity else 3),'incomplete helper graph')
    for dest,outgoing in edges:
        link_edge(outgoing,boundaries[dest])
    return dict(elf_sha256=hashlib.sha256(binary).hexdigest(),edges=results,
                model=lemmas(),scope='Decoded register transitions and integer lemmas. Composition uses the documented cut-point invariants and the sBPF local-call ABI.')


def scaled_proof(binary,power,inline=False):
    b=10**9
    ops=list(struct.iter_unpack('<BBhi',binary[120:]))[power-(17 if inline else 18):power]
    # This schedule computes lm/B first, then hm+kl+floor(lm/B).
    expected=[(191,36,0,0),(191,53,0,0),(151,4,0,b),(151,5,0,b),
              (55,2,0,b),(55,3,0,b),(191,64,0,0),(47,80,0,0),(55,0,0,b),
              (47,52,0,0),(47,37,0,0),(15,64,0,0),(15,80,0,0),(55,0,0,b),
              (47,50,0,0),(15,32,0,0),(183,5,0,0),(149,0,0,0)]
    if inline:del expected[-2]
    check(ops==expected,'unrecognized scaled product')
    h,k,l,m,u,r,t,w=z.Reals('h k l m u r t w')
    s=z.SolverFor('QF_NRA')
    for v in (h,k,l,m,u,r,t,w):s.add(v>=0)
    s.add(h<=b,k<=b,l<b,m<b,u<b,r<b,w<=b-1,l*m==u*b+r,
          h*m+k*l+u==t*b+w)
    s.add(z.Or((h*b+l)*(k*b+m)!=(h*k+t)*b*b+w*b+r,
               w*b+r>=b*b,h*m+k*l+u>=2**64,h*k+t>=2**64))
    check(s.check()==z.unsat,'scaled product bound')


def compact_cuts(code,width):
    """Validate new edges, then use the established logical cut addresses."""
    check(width==29,'unexpected compact power')
    raw=code[width:]
    check(raw[60:63]==[(24,3,0,0),(0,0,0,-(1<<31)),(61,52,34,0)],
          'invalid normalization shortcut')
    # For a high-bit-set divisor every normalization comparison succeeds.
    # The multiplier remains 1, the split overwrites scratch r3.
    d=z.BitVec('already_normalized',64)
    solver=z.Solver()
    solver.add(ge(d,word(1<<63)),z.Or(*(lt(d,word(1<<(64-k))) for k in (16,8,4,2,1))))
    check(solver.check()==z.unsat,'normalization bypass')
    check(raw[100]==(123,26,-8,0) and raw[146]==(121,161,-8,0),'ABI save pair')
    # Check all digit paths stay inside the save/restore region. No other
    # stack accesses are accepted by the arithmetic interpreter.
    remove={60,61,62,100,146}
    def logical(i):
        return i-sum(j<i for j in remove)
    result=[]
    for i,(op,ds,o,k) in enumerate(code,-width):
        if i in remove:continue
        if op==5 or op&~8 in jumps:
            dest=i+1+o
            check(dest not in remove-{146} and
                  (101<=i<146)==(101<=dest<=146),'invalid compact edge')
            o=logical(dest)-logical(i)-1
        if 101<=i<146:check(op not in (149,133),'early digit exit')
        result.append((op,ds,o,k))
    return result


def restore_digit_addresses(code,width):
    """Restore logical PCs only. Execute the actual in-place remainder operations."""
    # A padded jump only skips unused addresses. The register updates and
    # both correction paths are still checked against the original cut rules.
    omitted={0,79,94,96,100,113,114}
    if len(code)==width+111:
        # MOV32 consumes one slot where MOV64 and modulo consumed two.
        # Preserve the three actual instructions for symbolic execution.
        for i, registers in ((4,0x26),(6,0x37),(59,0x07)):
            check(code[width+i]==(0xbc,registers,0,0),'unexpected low word extraction')
        omitted.update((6,9,63))
    pcs=[i for i in range(-width,121) if i not in omitted]
    out=[]
    for index,(op,ds,off,k) in enumerate(code):
        pc=pcs[index]
        while len(out)<pc+width:
            out.append((5,0,0,0))
        if op==5 or op&~8 in jumps:
            dest=index+1+off
            check(0<=dest<len(pcs),'invalid digit branch')
            off=pcs[dest]-pc-1
        out.append((op,ds,off,k))
    return out


def quotient_cuts(code,width):
    """Use common logical addresses for digit proofs after the shorter scale block."""
    raw=code[width:]
    # r9 starts at B. Split both limbs before reusing it for the step.
    # Rename this value to logical r1 and represent <<32 as *B.
    check(width in (29,39) and raw[73:77]==[(191,6,0,0),(63,150,0,0),(159,144,0,0),
                                      (47,57,0,0)],'divisor register allocation')
    def logical(i):
        return i+5*(i>=23)+19*(i>=70)+(i>=77)
    out=[]
    for i,(op,ds,off,k) in enumerate(code,-width):
        if i in (23,70):
            n=5 if i==23 else 19
            out.extend([(5,0,n-1,0)]+[(0,0,0,0)]*(n-1))
        if i==76:
            out.extend([(191,49,0,0),(47,145,0,0)])
            continue
        if op==5 or op&~8 in jumps:
            dest=i+1+off
            check(not 73<=dest<=76 and not (i<77<=dest<117),'invalid split edge')
            off=logical(dest)-logical(i)-1
        if 77<=i<117:
            check(ds&15 not in (1,9),'digit clobber')
            if op==103:
                check(k==32 and ds in (2,6,7),'unexpected digit shift')
                op,ds,k=47,ds+144,0
            elif ds>>4==9:ds-=128
            else:check(ds>>4!=1,'unexpected base read')
        out.append((op,ds,off,k))
    return out


def product_bounds():
    # a=xB+y, b=uB+v. Split y*v and the cross sum into radix digits.
    M=B*B
    x,y,u,v,h,l,q,r=z.Reals('x y u v h l q r')
    for carry in (0,1):
        s=z.SolverFor('QF_NRA')
        for a in (x,y,u,v,h,l,q,r):s.add(a>=0,a<=B-1)
        t=x*v+h
        s.add(y*v==h*B+l, y*u+t==carry*M+q*B+r)
        high=x*u+carry*B+q
        s.add(z.Or(t>=M,high>=M,r*B+l>=M,(x*B+y)*(u*B+v)!=high*M+r*B+l,
                   q*B+r>=t if carry else q*B+r<t))
        check(s.check()==z.unsat,'upper product carry')


def quotient_bounds():
    # Integer Euclidean division encoded over the reals with unit gaps.
    M=B*B
    d,m,r,h,x,y,u,v,t,w=z.Reals('divisor multiplier residue high upper lower carry rem top digit')
    s=z.SolverFor('QF_NRA')
    s.add(d>=B,d<=M-1,h>=0,h<=d-1,m>=1,z.Or(m==1,m>=2),
          m*d+r==M-1,r>=0,r<=d-1)
    for a in (x,y,v,w):s.add(a>=0,a<=B-1)
    s.add(u>=0,t>=0,y*m==u*B+v,x*m+u==t*B+w)
    s.add(z.Or(m>=B,m*d>=M,m*d<M//2,y*m>=M,x*m+u>=M,h*m+t>=d*m,
               (h*M+x*B+y)*m!=(h*m+t)*M+w*B+v,w*B+v>=M))
    check(s.check()==z.unsat,'quotient scaling bounds')
