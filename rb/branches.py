"""Independent bit-vector semantics for fixed single-account branching kernels."""
import ast
import hashlib
import operator
import struct
import z3 as z
from .language import check, expression, SIZES
from .sbpf import ALU, LOAD, STORE, JUMPS, elf

MASK = (1 << 64) - 1
def word(n):
    return z.BitVecVal(n, 64)

compare = dict(zip(("==","!=",">",">=","<","<="),
                   (operator.eq,operator.ne,z.UGT,z.UGE,z.ULT,z.ULE)))
math = dict(zip(("+","-","*","/","%","&","|","^"),
                (operator.add,operator.sub,operator.mul,z.UDiv,z.URem,
                 operator.and_,operator.or_,operator.xor)))
def ordered(op):
    # Canonical operand order prevents bit-blasting two equivalent dividers
    # when register allocation swapped the inputs of a commutative operation.
    def apply(a,b):
        a,b=z.simplify(a),z.simplify(b)
        return op(a,b) if a.get_id()<=b.get_id() else op(b,a)
    return apply


for symbol in ("+","*","&","|","^"):
    math[symbol]=ordered(math[symbol])

symbols = dict(zip((ast.Eq,ast.NotEq,ast.Gt,ast.GtE,ast.Lt,ast.LtE,
                    ast.Add,ast.Sub,ast.Mult,ast.Div,ast.Mod,ast.BitAnd,ast.BitOr,ast.BitXor),
                   [*compare,*math]))


def checked_remainder(n):
    """Recognize Euclidean residuals independently of target instruction selection."""
    if not isinstance(n.op,ast.Sub) or not isinstance(n.left,ast.Name):return False
    product=n.right
    if not (isinstance(product,ast.BinOp) and isinstance(product.op,ast.Mult)
            and isinstance(product.right,ast.Name)):return False
    quotient=product.left
    if not (isinstance(quotient,ast.BinOp) and isinstance(quotient.op,ast.Div)
            and isinstance(quotient.left,ast.Name) and isinstance(quotient.right,ast.Name)
            and quotient.left.id==n.left.id and quotient.right.id==product.right.id):return False
    # For unsigned division by nonzero b, a=q*b+r and 0<=r<b.
    # Check that neither intermediate traps and the residual is r.
    a,b,q,r=z.Ints('lemma_a lemma_b lemma_q lemma_r')
    proof=z.Solver()
    proof.add(a>=0,a<=MASK,b>0,b<=MASK,q>=0,r>=0,r<b,a==q*b+r)
    proof.add(z.Or(q>MASK,q*b>MASK,q*b>a,a-q*b!=r))
    check(proof.check()==z.unsat,'Euclidean residual lemma failed')
    return True


def summary(name,args):
    """Exact unsigned arithmetic at the verified local-call boundaries."""
    from .ratio import MODES, SCALE
    def wide(x):
        return z.ZeroExt(64,x)
    def low(x):
        return z.Extract(63,0,x)
    if name in MODES:
        a,b,d=map(wide,args)
        product=a*b
        bias={'muldiv':0,'muldiv_up':d-1,'muldiv_strict':-1}[name]
        # (2**64-1)**2 + (2**64-2) fits in 128 bits.
        quotient=z.UDiv(product+bias,d)
        valid=z.And(d!=0,z.Extract(127,64,quotient)==0)
        if name=='muldiv_strict':
            valid=z.And(valid,product!=0)
        return low(quotient),valid
    check(name=='pow_scaled','unsupported routine')
    base,count=args
    valid=z.And(z.ULE(base,SCALE),z.ULE(count,65535))
    acc=word(SCALE)
    def times(x,y):
        return low(z.UDiv(wide(x)*wide(y),SCALE))
    for bit in range(16):
        acc=z.If(z.Extract(bit,bit,count)==1,times(acc,base),acc)
        base=times(base,base)
    return acc,valid


def reference(program, env, widths, normalize, specialize=False, intervals=False, align_add=False, carry=False, guarded_math=False, tracking=False):
    """Successful IR paths. Overflow and failed requirements remove a path."""
    active = [(env.copy(), z.BoolVal(True))]
    stack = []
    for _, row in program.body[:-1]:
        head = row[0]
        if head == 'else':
            other, _ = stack.pop()
            stack.append(([],active))
            active = other
            continue
        if head == 'end':
            other, done = stack.pop()
            active.extend(other if done is None else done)
            continue
        out, other = [], []
        for values, guard in active:
            limits=values.get(None,{}).copy() if tracking else {}
            if tracking:
                from .proof35 import tighten, bounded_ratio
                values[None]=limits
                tighten(guard,limits)
            def cap(x):
                if z.is_bv_value(x):return x.as_long()
                hi=limits.get(x,MASK)
                pending=[guard]
                while pending:
                    g=pending.pop()
                    if z.is_and(g):pending.extend(g.children())
                    elif g.decl().kind()==z.Z3_OP_ULEQ and z.eq(g.arg(0),x) and z.is_bv_value(g.arg(1)):
                        hi=min(hi,g.arg(1).as_long())
                return hi
            def value(n):
                nonlocal guard
                if isinstance(n, (ast.Name,ast.Attribute)):
                    return values[ast.unparse(n)]
                if isinstance(n,ast.Constant):
                    check(type(n.value) is int and 0<=n.value<=MASK,'unsupported literal')
                    return word(n.value)
                if isinstance(n,ast.Compare):
                    check(len(n.ops)==1,'chained comparison')
                    if carry and isinstance(n.ops[0],ast.Gt):
                        rhs=n.comparators[0]
                        if (isinstance(rhs,ast.BinOp) and isinstance(rhs.op,ast.Sub)
                                and isinstance(rhs.left,ast.Constant) and rhs.left.value==MASK):
                            # x > MAX-y iff x+y wraps below y.
                            x,y=value(n.left),value(rhs.right)
                            return z.ULT(x+y,y)
                    return compare[symbols[type(n.ops[0])]](value(n.left),value(n.comparators[0]))
                if specialize and isinstance(n,ast.Call):
                    args=[value(a) for a in n.args]
                    if tracking:
                        fast=bounded_ratio(n.func.id,args,cap,limits)
                        if fast is not None:return fast
                    if (n.func.id=="muldiv" and isinstance(n.args[0],ast.Name) and z.is_bv_value(args[2]) and
                            0<args[2].as_long()<1<<31 and cap(args[1])<=args[2].as_long()):
                        x,y,d=args
                        prove_bounded(d.as_long())
                        return z.UDiv(x,d)*y + z.UDiv(z.URem(x,d)*y,d)
                    if tracking and n.func.id=='pow_scaled':
                        from .proof35 import power
                        result,ok=power(*args)
                    else:result,ok=summary(n.func.id,args)
                    if tracking and n.func.id=='pow_scaled':
                        limits[result]=10**18
                    if tracking and n.func.id=='muldiv':
                        den=args[2]
                        if den.decl().kind()==z.Z3_OP_BSUB and z.is_bv_value(den.arg(0)):
                            minimum=den.arg(0).as_long()-cap(den.arg(1))
                            if minimum>0:
                                limits[result]=min(MASK,cap(args[0])*cap(args[1])//minimum)
                    guard=z.And(guard,ok)
                    return result
                check(isinstance(n,ast.BinOp),'unsupported scalar expression')
                if normalize and checked_remainder(n):
                    a,b=value(n.left),value(n.right.right)
                    guard=z.And(guard,b!=0)
                    return z.URem(a,b)
                a,b = value(n.left),value(n.right)
                op = symbols[type(n.op)]
                result = math[op](a,b)
                if tracking and op=='-':limits[result]=cap(a)
                if intervals:
                    x,y=cap(a),cap(b)
                    if op in ('+','*'):
                        bound=x+y if op=='+' else x*y
                        if bound<=MASK:
                            limits[result]=bound
                            return result
                    if op=='/' and z.is_bv_value(b) and b.as_long():
                        limits[result]=x//b.as_long()
                if intervals and op=='+' and z.is_bv_value(b) and b.as_long()==1:
                    guard=z.And(guard,canonical_words(z.simplify(result,som=True))!=0)
                    return result
                # For unsigned modular addition the sum is below either operand
                # exactly on carry. Match the register form for product accumulation.
                if op=='+' and align_add and isinstance(n.right,ast.BinOp) and isinstance(n.right.op,ast.Mult):
                    guard=z.And(guard,z.UGE(result,a))
                    return result
                def assumes(g,test):
                    return z.eq(g,test) or (z.is_and(g) and any(assumes(t,test) for t in g.children()))
                if op=='+':
                    # In the non-carry arm x <= MAX-y already implies x+y fits.
                    known=guarded_math and assumes(guard,z.Not(z.UGT(a,word(MASK)-b)))
                    if not known:guard=z.And(guard,z.UGE(result,b))
                if op=='-':
                    # A strict inequality establishes both subtractions in
                    # x-y-1, including the overflow arm of modular additions.
                    known=guarded_math and (assumes(guard,z.UGT(a,b)) or (
                        z.is_bv_value(b) and b.as_long()==1 and a.decl().kind()==z.Z3_OP_BSUB
                        and assumes(guard,z.UGT(a.arg(0),a.arg(1)))))
                    if not known:guard=z.And(guard,z.UGE(a,b))
                if op=='*' and specialize:
                    if cap(a)*cap(b)<=MASK:return result
                    if intervals and z.is_bv_value(a) and not z.is_bv_value(b):a,b=b,a
                    guard=z.And(guard,z.Or(b==0,z.ULE(a,z.UDiv(word(MASK),b))))
                elif op=='*':guard=z.And(guard,z.Extract(127,64,z.ZeroExt(64,a)*z.ZeroExt(64,b))==0)
                if op in ('/','%'):
                    if intervals:b=canonical_words(z.simplify(b,som=True))
                    guard=z.And(guard,b!=0)
                return result
            if head in ('require','if'):
                pred = value(row[1])
                if head=='if':
                    known=z.simplify(pred) if specialize else pred
                    if not z.is_true(known):other.append((values.copy(),z.And(guard,z.Not(pred))))
                    if z.is_false(known):continue
                guard=z.And(guard,pred)
            elif head!='prove':
                check('=' in row,'unsupported branch statement')
                i=row.index('=')
                key=row[1] if head in ('let','var') else ast.unparse(expression(row[:i]))
                values[key]=value(expression(row[i+1:]))
                if widths.get(key)==1:guard=z.And(guard,z.ULE(values[key],255))
            out.append((values,guard))
        if head=='if':stack.append((other,None))
        active=out
    return active

def execute(code, memory, fields, targets=None, intervals=False, *, statuses=False, ratio_summary=None):
    reads={v:k for k,v in LOAD.items()}
    writes={v:k for k,v in STORE.items()}
    jumps={v:k for k,v in JUMPS.items()}
    alu={v:k for k,v in ALU.items()}
    pointer=z.BitVec('abi_base',64)
    initial={k:z.BitVec('entry_'+str(k),64) for k in range(10)} if targets else {}
    if targets and targets.get("zero_r0"):initial[0]=word(0)
    initial[1]=pointer
    pending=[(0,initial,memory,z.BoolVal(True))]
    visits=0
    while pending:
        pc,regs,mem,guard=pending.pop()
        while True:
            if targets and pc==targets.get('pair'):
                from .pairproof import certify
                check(pc==certify(code),'wrong pair entry')
                check(z.eq(regs[1],pointer),'pair output base')
                a,d,x,y=(regs[k] for k in (9,0,6,8))
                proof=z.Solver()
                proof.add(guard,z.Or(d==0,z.UGT(a,d),z.UGT(y,d)))
                check(proof.check()==z.unsat,'unproved ratio domain')
                for off,v in [(104,x),(112,d-y)]:
                    check((1,off,8) in fields,'pair output')
                    mem[1,off,8],ok=summary('muldiv',[a,v,d])
                    guard=z.And(guard,ok)
                yield mem,guard
                break
            visits+=1
            check(0<=pc<len(code) and visits<=20000,'branch validation limit')
            op,ds,off,imm=code[pc]
            d,s=ds&15,ds>>4
            pc+=1
            base=op & ~8
            check(d<=10 and s<=10,'invalid register')
            if op==0x85 and s==1 and targets:
                target=targets[pc+imm]
                if target=='spend37':
                    # Check the entire leaf before interpreting its two
                    # caller-saved writes. No equation about fee caps needed.
                    body=[(191,130,0,0)]
                    for rate in (195,30):
                        body.extend([(191,131,0,0),(39,3,0,rate),(7,3,0,9999),
                                     (55,3,0,10000),(15,50,0,0)])
                    body.append((149,0,0,0))
                    check(code[pc+imm:pc+imm+len(body)]==body,'unexpected fee leaf')
                    regs[2]=regs[8]
                    for rate in (195,30):
                        regs[3]=z.UDiv(regs[8]*rate+9999,word(10000))
                        regs[2]+=regs[3]
                    continue
                if target=='ratio':
                    from .ratio import MODES
                    name=next(k for k,v in MODES.items() if v==z.simplify(regs[5]).as_long())
                    args=[regs[i] for i in (2,3,4)]
                else:
                    check(target=='power','unknown helper')
                    name,args='pow_scaled',[regs[2],regs[3]]
                if name=='pow_scaled' and targets.get('abstract_power'):
                    from .proof35 import power
                    result,ok=power(*args)
                elif target=="ratio" and ratio_summary is not None:result,ok=ratio_summary(name,args)
                else:result,ok=summary(name,args)
                for i in range(2 if targets.get("preserves_base") else 1,5):
                    regs[i]=z.FreshConst(z.BitVecSort(64))
                regs[0],regs[5]=result,z.If(ok,word(0),word(1))
                continue
            if op==0x95:
                if statuses:
                    yield regs[0],guard
                else:
                    yield mem,z.And(guard,regs[0]==0)
                break
            if op==5 or base in jumps:
                check(off>=0 and pc+off<len(code),'invalid jump')
                if op==5:
                    pc+=off
                    continue
                rhs=regs[s] if op&8 else word(imm)
                cond=compare[jumps[base]](regs[d],rhs)
                known=z.simplify(cond) if targets is not None else cond
                if z.is_true(known):
                    pc+=off
                    continue
                if not z.is_false(known):
                    pending.append((pc+off,regs.copy(),mem.copy(),z.And(guard,cond)))
                guard=z.And(guard,z.Not(cond))
                if op==85 and d==5 and imm==0:regs[d]=word(0)
                continue
            if op==0x7a:
                check(d==1 and s==0 and z.eq(z.simplify(regs[1]),pointer)
                      and (1,off,8) in fields,'invalid constant output store')
                mem[1,off,8]=word(imm)
                continue
            if op in writes:
                if d==1:check(z.eq(z.simplify(regs[1]),pointer),'invalid output base')
                loc=(d,off,writes[op])
                check(loc in fields or (d==10 and off in range(-4096,0,8) and writes[op]==8),'invalid store')
                mem[loc]=regs[s] & ((1<<(8*writes[op]))-1)
                continue
            if targets and d==1 and op==191:
                check(z.eq(z.simplify(regs[s]),pointer),"invalid register restore")
                regs[1]=regs[s]
                continue
            if targets and d==1 and op in reads and s==10:
                regs[1]=mem[s,off,reads[op]]
                check(z.eq(z.simplify(regs[1]),pointer),'invalid restored base')
                continue
            if op in reads and s==1:check(z.eq(z.simplify(regs[1]),pointer),'invalid input base')
            check(d not in (1,10),'changed base register')
            if op in reads:regs[d]=mem[s,off,reads[op]]
            elif op==0xbf:regs[d]=regs[s]
            elif op==0xbc:
                check(d==s and d in regs and off==imm==0,'invalid self MOV32')
                regs[d]=z.ZeroExt(32,z.Extract(31,0,regs[d]))
            elif op==0xb7:regs[d]=word(imm)
            elif op in (0x67,0x77):
                check(0<=imm<64,"invalid shift")
                regs[d]=z.LShR(regs[d],imm) if op==0x77 else regs[d]<<imm
            elif op==0x18:
                check(code[pc][:3]==(0,0,0),'bad immediate')
                regs[d]=word((imm & 0xffffffff)+(code[pc][3]<<32))
                pc+=1
            elif base in alu:
                rhs=regs[s] if op&8 else word(imm)
                if alu[base] in ('/','%'):
                    if intervals:rhs=canonical_words(z.simplify(rhs,som=True))
                    guard=z.And(guard,rhs!=0)
                regs[d]=math[alu[base]](regs[d],rhs)
            else:raise ValueError('unsupported branch opcode '+hex(op))

def common_widths(paths):
    """Reduce bit-blasting only for upper bounds required by every success path."""
    def caps(expr):
        if z.is_and(expr):
            for arg in expr.children():
                yield from caps(arg)
            return
        neg=z.is_not(expr)
        cmp=expr.arg(0) if neg else expr
        if cmp.decl().kind() != (z.Z3_OP_UGT if neg else z.Z3_OP_ULEQ):return
        x,y=map(z.simplify,cmp.children())
        if z.is_const(x) and x.decl().kind()==z.Z3_OP_UNINTERPRETED and z.is_bv_value(y):
            yield x,max(1,y.as_long().bit_length())
    guards=[set(caps(g)) for _,g in paths if not z.is_false(z.simplify(g))]
    if not guards:return []
    # Outside these common bounds both programs reject. Inside them,
    # replacing high bits by zeros is the identity. Keep the exact guards.
    widths={}
    for x,w in set.intersection(*guards):widths[x]=min(w,widths.get(x,x.size()))
    return [(x,z.ZeroExt(x.size()-w,z.Extract(w-1,0,x))) for x,w in widths.items() if w<x.size()]


def canonical_words(expr):
    """Sort flattened modular sums/products after Z3 distributes constants."""
    cache={}
    def visit(t):
        if t in cache:return cache[t]
        args=[visit(x) for x in t.children()]
        kind=t.decl().kind()
        if kind in (z.Z3_OP_BADD,z.Z3_OP_BMUL):
            args.sort(key=lambda x:x.get_id())
            result=args[0]
            for x in args[1:]:
                result=result+x if kind==z.Z3_OP_BADD else result*x
        else:result=t.decl()(*args) if args else t
        cache[t]=result
        return result
    return visit(expr)


def _fixed_abi(p,binary,operation=None,*,allow_functions=False):
    check(binary==elf(binary[120:]) and len(binary)%8==0,'unsupported ELF')
    code=list(struct.iter_unpack('<BBhi',binary[120:]))
    a,=p.accounts.values()
    check(a.flags<= {'mut','owned','signer'} and (allow_functions or not p.functions) and not p.pdas,'unsupported layout')
    start=10352+((a.size+7)&~7)
    mem={(1,0,8):word(1),(1,88,8):word(a.size),(1,start-8,8):word(p.input_size)}
    for offset,flag in [(9,'signer'),(10,'mut')]:
        mem[1,offset,1]=word(1) if flag in a.flags else z.ZeroExt(63,z.BitVec(flag,1))
    for i in range(4):
        k=z.BitVec('program.'+str(i),64)
        mem[1,start+p.input_size+8*i,8]=k
        mem[1,48+8*i,8]=k if 'owned' in a.flags else z.BitVec('owner.'+str(i),64)
    env,widths,fields={},{},{}
    for label,layout,bias in [('',p.inputs,start),(a.name+'.',a.fields,8)]:
        for name,(off,kind) in layout.items():
            check(kind in ('u8','u64'),'unsupported field')
            key=label+name
            w=widths[key]=SIZES[kind]
            loc=(1,bias+off,w)
            env[key]=mem[loc]=z.ZeroExt(64-w*8,z.BitVec('data.'+key,w*8))
            if key=="op" and operation is not None:
                env[key]=mem[loc]=word(operation)
            if label:fields[loc]=key
    return code,mem,env,widths,fields


def prove_status(p, binary, specification):
    """Prove exact exit codes and coverage for a fixed ABI without helper calls."""
    code,mem,env,_,fields = _fixed_abi(p,binary)
    expected = specification(env)
    check(z.is_bv(expected) and expected.size()==64, 'expected a u64 error specification')
    paths = list(execute(code,mem,fields,statuses=True))
    solver = z.Solver()
    solver.set(timeout=15000)
    # A trap or a missing path must not make an assertion vacuously true.
    missing = z.Not(z.Or(*[guard for _,guard in paths]))
    wrong = [z.And(guard,status!=expected) for status,guard in paths]
    goal = z.simplify(z.Or(missing,*wrong))
    # First prove a stronger claim with unconstrained quotients. Only an
    # unsat result transfers. Confirm potential witnesses on the exact goal.
    quotients = []
    seen = set()
    pending = [goal]
    while pending:
        term = pending.pop()
        if term in seen:
            continue
        seen.add(term)
        if term.decl().kind() in (z.Z3_OP_BUDIV, z.Z3_OP_BUDIV_I):
            quotients.append((term,z.FreshConst(term.sort())))
        else:
            pending.extend(term.children())
    if quotients:
        solver.add(z.substitute(goal,*quotients))
    verdict = solver.check() if quotients else z.unknown
    if verdict != z.unsat:
        solver.reset()
        solver.set(timeout=15000)
        solver.add(goal)
        verdict = solver.check()
    if verdict==z.sat:
        raise ValueError('status counterexample: '+str(solver.model()))
    check(verdict==z.unsat, 'status proof inconclusive')
    return dict(status='proved', exits=len(paths), elf_sha256=hashlib.sha256(binary).hexdigest(),
                scope='All scalar inputs on a valid fixed one-account ABI, exact exit code only')


def validate(p,binary,*,operation=None,targets=None,intervals=False,incremental=False,split_zero=None,outputs_only=False,signed_factors=False,guarded_math=False):
    code,mem,env,widths,fields=_fixed_abi(p,binary,operation)
    if outputs_only:
        # The interpreter validates every read and write address. For each
        # potential success, reject dependence on the old account contents.
        old={env[name].get_id() for name in fields.values()}
        seen={}
        count=0
        for state,guard in execute(code,mem,fields,targets,intervals):
            if z.is_false(z.simplify(guard)):continue
            count+=1
            check(z.is_true(z.simplify(state[1,96,8]==1)),'missing success status')
            pending=[guard]+[state[loc] for loc in fields]
            while pending:
                node=pending.pop()
                if node.get_id() in seen:continue
                check(node.get_id() not in old,'depends on stale output')
                seen[node.get_id()]=node
                pending.extend(node.children())
        check(count>0,'no candidate success')
        return dict(operation=operation,candidate_paths=count)
    paths=reference(p,env,widths,any(op & ~8 == ALU["%"] for op,*_ in code),operation is not None,intervals,incremental,signed_factors and not guarded_math,guarded_math)
    actual=list(execute(code,mem,fields,targets,intervals))
    accepted=z.Or(*(g for _,g in paths))
    success=z.Or(*(g for _,g in actual))
    replacements=common_widths(paths+actual)
    queries=0
    shared=z.SolverFor("QF_UFBV") if incremental else None
    def prove(formula):
        # Split the zero multiplier before abstracting nonlinear terms.
        if incremental and split_zero in p.inputs:
            factor=env[split_zero]
            discharge(z.substitute(formula,(factor,word(0))))
            discharge(z.And(factor!=0,formula))
        else:discharge(formula)

    def discharge(formula):
        nonlocal queries
        if replacements:formula=z.substitute(formula,*replacements)
        formula=z.simplify(formula,sort_sums=True,som=True)
        if intervals:
            formula=z.simplify(canonical_words(formula))
        if z.is_false(formula):return
        if targets:
            # Forget non-linear terms first. Unsat for arbitrary replacements
            # implies unsat for the concrete functions. Fall back on SAT/unknown.
            seen=set()
            todo=[formula]
            abstract=[]
            while todo:
                t=todo.pop()
                if t.get_id() in seen:continue
                seen.add(t.get_id())
                if t.decl().kind() in (z.Z3_OP_BUDIV_I,z.Z3_OP_BMUL,z.Z3_OP_BUREM_I):
                    abstract.append((t,z.FreshConst(t.sort())))
                else:todo.extend(t.children())
            if abstract:
                quick=z.SolverFor("QF_UFBV")
                quick.set(timeout=30000 if signed_factors else 8000)
                if incremental:
                    # Preserve congruence when two paths pick equal operands.
                    # A fresh function per operation and sort overapproximates
                    # machine arithmetic, so only UNSAT can discharge the goal.
                    functions={}
                    cache={}
                    def relax(t):
                        if t in cache:return cache[t]
                        args=[relax(x) for x in t.children()]
                        kind=t.decl().kind()
                        if kind in (z.Z3_OP_BUDIV_I,z.Z3_OP_BMUL,z.Z3_OP_BUREM_I):
                            sig=tuple(x.sort() for x in args)+(t.sort(),)
                            if (kind,sig) not in functions:
                                functions[kind,sig]=z.FreshFunction(*sig)
                            # Preserve multiplication by opposite constants across
                            # carry tests after modular subtraction is distributed.
                            negative=False
                            if signed_factors and kind==z.Z3_OP_BMUL:
                                for i,arg in enumerate(args):
                                    if z.is_bv_value(arg) and arg.as_signed_long()<0:
                                        args[i]=z.simplify(-arg)
                                        negative=not negative
                            value=functions[kind,sig](*args)
                            if signed_factors and kind==z.Z3_OP_BMUL and len(args)==2:
                                for i,arg in enumerate(args):
                                    if z.is_bv_value(arg) and arg.as_long()==1:value=args[1-i]
                            if negative:value=-value
                        else:value=t.decl()(*args) if args else t
                        cache[t]=value
                        return value
                    quick.add(relax(formula))
                else:quick.add(z.substitute(formula,*abstract))
                queries+=1
                if quick.check()==z.unsat:return
        solver=shared if incremental else z.SolverFor("QF_UFBV" if targets else "QF_BV")
        if incremental:solver.push()
        solver.set(timeout=240000 if targets else 30000)
        solver.add(formula)
        queries+=1
        result=solver.check()
        if incremental:solver.pop()
        check(result==z.unsat,'branch equivalence '+('counterexample' if result==z.sat else 'inconclusive'))
    prove(accepted!=success)
    if signed_factors:
        # All path pairs at once so shared predicates remain shared in the DAG.
        differences=[]
        for state,guard in actual:
            if z.is_false(z.simplify(guard)):continue
            for values,cond in paths:
                diff=z.Or(*(state[loc]!=values[key] for loc,key in fields.items()))
                differences.append(z.And(guard,cond,diff))
        prove(z.Or(*differences))
    # Solve path pairs separately. Unrelated arms often have incompatible
    # guards and expensive division expressions which need never be compared.
    for state,guard in ([] if signed_factors else actual):
        if z.is_false(z.simplify(guard)):continue
        for values,cond in paths:
            diff=z.Or(*(state[loc]!=values[key] for loc,key in fields.items()))
            prove(z.And(guard,cond,diff))
    return dict(**({'operation':operation} if operation is not None else {}),status='proved',ir_paths=len(paths),machine_paths=len(actual),
                solver_queries=queries,elf_sha256=hashlib.sha256(binary).hexdigest())


def prove_bounded(d):
    """Prove the floor identity and each machine bound over mathematical integers."""
    check(0 < d < 1 << 31, 'invalid constant divisor')
    q,r,y,t=z.Ints('quot rem factor tail')
    s=z.Solver()
    s.set(timeout=10000)
    s.add(q>=0,r>=0,r<d,q*d+r<=MASK,y>=0,y<=d,t>=0,t*d<=r*y,r*y<(t+1)*d)
    for goal in (q*y<=q*d,r*y<=r*d,t<=r,q*y+t<=MASK,r*y<=MASK,
                 (q*y+t)*d<=(q*d+r)*y,(q*d+r)*y<(q*y+t+1)*d):
        s.push()
        s.add(z.Not(z.simplify(goal,som=True)))
        check(s.check()==z.unsat,'unproved division bound '+str(goal))
        s.pop()
        s.add(goal)
