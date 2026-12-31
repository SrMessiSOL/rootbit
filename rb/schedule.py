"""Global allocation for immutable arguments and local scheduling for proven-safe trees."""
import ast
from collections import Counter
from .language import SIZES
from .opt import bounds

def layout(c):
    p=c.p
    if not c.modern or len(p.accounts)!=1 or p.pdas or p.functions:return False
    a=next(iter(p.accounts.values()))
    if a.target or a.size is None or "clockvar" in a.flags or "token" in a.flags or any(k=="pubkey" for _,k in p.inputs.values()):return False
    if any(row[0] in ("invoke", "__rbi_text") for _,row in p.body):return False
    if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
           and n.func.id in ("wire8", "wire64", "wire_len", "key_word", "rent_minimum")
           for _, row in p.body for e in row if isinstance(e, ast.expr) for n in ast.walk(e)):
        return False
    offset=10344+((a.size+7)&~7)
    if offset+p.input_size+40>32767:return False
    # r1 stays at the loader buffer. In a single-record ABI the first account
    # cannot alias an earlier one. Data size is checked before using offsets.
    if c._entry_arity != 1:
        c.load(2,1)
        c.check("!=",2,1,1)
    c.record_bias=8
    a.reg=1
    for flag,i in (("signer",1),("mut",2)):
        if flag in a.flags:
            c.load(2,1,i,1)
            c.check("!=",2,1,i+2)
    c.load(2,1,80)
    c.check("!=",2,a.size,6)
    c.load(2,1,offset-8)
    c.check("!=",2,p.input_size,8)
    if "owned" in a.flags:c.compare_keys((1,40),(1,offset+p.input_size),c.error(9))
    uses=Counter(t.id for _,row in p.body for e in row if isinstance(e,ast.expr)
                 for t in ast.walk(e) if isinstance(t,ast.Name) and t.id in p.inputs)
    c.free=[4,5,6,7,8,9,0]
    c.fixed=offset
    c.reg_input=True
    for name,count in uses.most_common():
        if count<2 or not c.free:break
        off,kind=p.inputs[name]
        r=c.free.pop()
        c.load(r,1,offset+off,SIZES[kind])
        c.pinned[name]=r
    return True

def register(c,n):
    return c.pinned.get(n.id) if isinstance(n,ast.Name) else None

def cost(n):
    if not isinstance(n,ast.BinOp):return 1
    if isinstance(n.right,ast.Constant) and 0<=n.right.value<2**31:return cost(n.left)
    a,b=cost(n.left),cost(n.right)
    return max(a,b)+int(a==b)

def schedule(c,node,regs,ops):
    """Only reorder when the entire tree is known non-trapping."""
    dst=regs[0]
    if not isinstance(node,ast.BinOp):
        if isinstance(node,ast.Constant):c.const(dst,node.value)
        elif node.id in c.pinned:c.mov(dst,c.pinned[node.id])
        elif node.id in c.locals:c.load(dst,10,c.locals[node.id][0])
        else:
            offset,kind=c.p.inputs[node.id]
            c.load(dst,1 if c.fixed else 0,(c.fixed or 0)+offset,SIZES[kind])
        return
    left,right=node.left,node.right
    op=ops[type(node.op)]
    if op in ('+','*','&','|','^') and cost(right)>cost(left):left,right=right,left
    if isinstance(right,ast.Constant) and right.value<2**31:
        schedule(c,left,regs,ops)
        c.alu(op,dst,right.value)
        return
    r=register(c,right)
    if r is not None:
        schedule(c,left,regs,ops)
    elif cost(right)>cost(left):
        schedule(c,right,regs,ops)
        schedule(c,left,regs[1:],ops)
        c.alu(op,regs[1],dst,reg=True)
        c.mov(dst,regs[1])
        return
    else:
        schedule(c,left,regs,ops)
        schedule(c,right,regs[1:],ops)
        r=regs[1]
    c.alu(op,dst,r,reg=True)

def schedulable(c,n):
    return (c.modern and (c.fixed or c.reg_input) and isinstance(n,ast.BinOp) and bounds(n,c.facts) is not None
            and cost(n)<=(2 if 4 in c.pinned.values() else 3) and all(t.id in c.pinned or t.id in c.locals or (t.id in c.p.inputs and c.p.inputs[t.id][1]!="pubkey") for t in ast.walk(n) if isinstance(t,ast.Name)))

def coalesce(c):
    """Reuse an immutable register after its last read on every successor path.
    Restrict rewrites to mov, ALU*, store with no interior jump targets."""
    from .sbpf import LOAD, STORE, ALU
    code=c.insns
    live=[set() for _ in range(len(code)+1)]
    targets=set(c.labels.values())
    for pc in reversed(range(len(code))):
        op,d,s,off,imm,_=code[pc]
        needed=set(live[pc+1])
        if isinstance(off,str):
            if op==5:needed.clear()
            needed.update(live[c.labels.get(off,len(code))])
            if op!=5:
                needed.add(d)
                if op&8:needed.add(s)
        elif op in LOAD.values() or op==0xbf:
            needed.discard(d)
            needed.add(s)
        elif op in STORE.values():needed.update((s,d))
        elif op in (0xb7,0x18):needed.discard(d)
        elif op&7==7:
            needed.add(d)
            if op&8:needed.add(s)
        elif op!=0:return  # Unknown effects. Leave this program intact.
        live[pc]=needed
    skip=set()
    for pc,(op,d,s,*_) in enumerate(code):
        if op!=0xbf or d!=2 or s not in c.pinned.values():continue
        end=pc+1
        while end<len(code):
            k,x,y,*_=code[end]
            if k&~8 not in ALU.values() or x!=2 or (k&8 and y in (2,s)):break
            end+=1
        if end>=len(code) or s in live[end+1]:continue
        k,x,y,off,imm,text=code[end]
        if k not in STORE.values() or x!=1 or y!=2:continue
        if any(i in targets for i in range(pc+1,end+1)):continue
        skip.add(pc)
        for j in range(pc+1,end):
            k,x,y,off,imm,text=code[j]
            code[j]=(k,s,y,off,imm,text.replace('r2 ',f'r{s} '))
        k,x,y,off,imm,text=code[end]
        code[end]=(k,x,s,off,imm,text.replace(', r2',f', r{s}'))
    new=[]
    index=[]
    for pc,insn in enumerate(code):
        index.append(len(new))
        if pc not in skip:new.append(insn)
    index.append(len(new))
    c.insns=new
    c.labels={label:index[pc] for label,pc in c.labels.items()}
    c.sections=[(name,index[pc]) for name,pc in c.sections]

def live_after(body):
    """Names read on any successor of each statement, including branch joins."""
    live=set()
    stack=[]
    result={}
    for line,words in reversed(body):
        head=words[0]
        if head=="end":
            stack.append((live.copy(),None))
        elif head=="else" and stack:
            join,_=stack[-1]
            stack[-1]=(join,live)
            live=join.copy()
        elif head=="if" and stack:
            join,other=stack.pop()
            live |= join if other is None else other
        if head=="let":
            result[line]=live.copy()
        # Conservatively retain names shadowed by subsequent bindings.
        for word in words:
            if isinstance(word,ast.expr):
                live.update(t.id for t in ast.walk(word) if isinstance(t,ast.Name))
    return result


def forward_loads(c):
    """Remove local reloads only within a basic block and before any aliasing write."""
    from .sbpf import LOAD, STORE, JUMPS
    reads=set(LOAD.values())
    stores=set(STORE.values())
    branches=set(JUMPS.values()) | {op+8 for op in JUMPS.values()}
    join=set(c.labels.values())
    code=[]
    positions={}
    known={}
    for pc,insn in enumerate(c.insns):
        positions[pc]=len(code)
        if pc in join:
            known.clear()
        op,d,s,off,imm,_=insn
        if op in reads and d!=s and known.get(d)==(op,s,off):
            continue
        code.append(insn)
        if op in branches:
            continue
        if op in reads:
            known={r:loc for r,loc in known.items() if r!=d and loc[1]!=d}
            if d!=s:
                known[d]=(op,s,off)
        else:
            known.clear()
            if op==STORE[8] and d!=s:
                known[s]=(LOAD[8],d,off)
    positions[len(c.insns)]=len(code)
    c.labels={k:positions[i] for k,i in c.labels.items()}
    c.sections=[(k,positions[i]) for k,i in c.sections]
    c.repeat_bounds={positions[i]:n for i,n in c.repeat_bounds.items()}
    for sites in getattr(c, "leaves", {}).values():
        sites[:] = [positions[i] for i in sites]
    c.insns=code


def snapshots(c):
    """Rematerialize immutable account reads before the first observable write."""
    from .sbpf import LOAD, STORE
    if not c.reg_input or any(w[0] in ('if','else','end','var','close') for _,w in c.p.body):
        return
    starts = [i for name,i in c.sections if name.endswith(' let')]
    if not starts:
        return
    first = min(starts)
    end = next((i for name,i in c.sections if i>=first and name.endswith(' invoke')),len(c.insns))
    if any(first < i < end for i in c.labels.values()):
        return
    immutable = {a.reg for a in c.p.accounts.values() if a.reg in range(6,10)}
    skip = set()
    # Local slots are live until return. Only rewrite if all uses precede a
    # possible mutation. The compiler never takes the address of a scalar let.
    slots = {slot for slot,mutable in c.locals.values() if not mutable}
    limit = next((i for i in range(first,end) if
                  c.insns[i][0] in STORE.values() and c.insns[i][1]!=10),end)
    for i in range(first,limit-1):
        op,d,s,off,_,_ = c.insns[i]
        if op!=LOAD[8] or s not in immutable or d!=2:
            continue
        op2,base,src,slot,_,_ = c.insns[i+1]
        if (op2,base,src)!=(STORE[8],10,2) or slot not in slots:
            continue
        uses = [j for j in range(i+2,len(c.insns)) if c.insns[j][0] in LOAD.values()
                and c.insns[j][2:4]==(10,slot)]
        if not uses or any(j>=limit or c.insns[j][0]!=LOAD[8] for j in uses):
            continue
        # Do not erase an r2 value carried into an instruction that reads it.
        if c.insns[i+2][0] not in LOAD.values() or c.insns[i+2][2]==2:
            continue
        for j in uses:
            r=c.insns[j][1]
            c.insns[j]=(op,r,s,off,0,f'ld64 r{r}, [r{s}{off:+d}]')
        skip.update((i,i+1))
    if skip:compact(c,skip)


def pair_keys(c):
    """Zip two identical-failure equality guards sharing the same right key."""
    from .sbpf import LOAD, JUMPS
    i=0
    skip=set()
    joins=set(c.labels.values())
    code=c.insns
    def group(j):
        return all(code[k][0:2]==(LOAD[8],2) and code[k+1][0:2]==(LOAD[8],3)
                   and code[k+2][:3]==(JUMPS['!=']+8,2,3)
                   and code[k+2][3]==code[j+2][3] and code[k+2][3] in c.failures.values()
                   and code[k][2] in (6,7,8,9) and code[k+1][2] in (6,7,8,9)
                   for k in range(j,j+12,3))
    while i+24<=len(code):
        if (group(i) and group(i+12) and code[i+2][3]==code[i+14][3]
                and code[i+1:i+12:3]==code[i+13:i+24:3]
                and not joins.intersection(range(i+1,i+24))):
            replacement=[]
            for k in range(i,i+12,3):
                replacement.extend([*code[k:k+3],code[k+12],code[k+14]])
            code[i:i+20]=replacement
            skip.update(range(i+20,i+24))
            i+=24
        else:i+=1
    if skip:compact(c,skip)


def compact(c,skip):
    positions={}
    new=[]
    for i,insn in enumerate(c.insns):
        positions[i]=len(new)
        if i not in skip:new.append(insn)
    positions[len(c.insns)]=len(new)
    c.labels={k:positions[v] for k,v in c.labels.items()}
    c.sections=[(k,positions[v]) for k,v in c.sections]
    c.repeat_bounds={positions[k]:v for k,v in c.repeat_bounds.items()}
    c.insns=new
    return positions


def dead_addresses(c):
    """Private account-pointer spills never escape or overlap a local."""
    from .sbpf import LOAD,STORE
    slots={a.slot for a in c.p.accounts.values() if a.slot is not None}
    for op,_,s,off,_,_ in c.insns:
        if op in LOAD.values() and s==10:slots.discard(off)
    skip={i for i,(op,d,s,off,_,_) in enumerate(c.insns)
          if op==STORE[8] and d==10 and s==1 and off in slots}
    if skip:compact(c,skip)


def inline_returns(c):
    """Replace unconditional edges to the common success epilogue by returns."""
    old = c.insns
    c.insns = []
    positions = []
    for insn in old:
        positions.append(len(c.insns))
        op, _, _, target, _, _ = insn
        if op == 5 and c.labels.get(target) == len(old):
            c.finish(0)
        else:
            c.insns.append(insn)
    positions.append(len(c.insns))
    c.labels = {k: positions[i] for k, i in c.labels.items()}
    c.sections = [(name, positions[i]) for name, i in c.sections]
    c.repeat_bounds = {positions[i]: n for i, n in c.repeat_bounds.items()}


def peel_dispatch(p):
    """Peel a straight-line leaf of a range-checked input switch.

    Only constant account initializers may precede the switch. Remove an
    initializer on the peeled path only if the leaf unconditionally replaces
    that exact field and all RHS values depend solely on immutable inputs.
    """
    rows = p.body
    def match(i, head, op):
        _, w = rows[i]
        if len(w) != 2 or w[0] != head:
            return None
        e = w[1]
        if (isinstance(e, ast.Compare) and len(e.ops) == 1 and isinstance(e.ops[0], op)
            and isinstance(e.left, ast.Name) and e.left.id in p.inputs
            and isinstance(e.comparators[0], ast.Constant) and type(e.comparators[0].value) is int):
            return e.left.id, e.comparators[0].value

    def store(w):
        return len(w)==5 and w[1]=='.' and w[3]=='=' and w[0] in p.accounts

    if len(rows)<12 or rows[-1][1]!=['accept']:
        return rows
    lo, hi = match(0,'require',ast.GtE), match(1,'require',ast.LtE)
    if not lo or not hi or lo[0]!=hi[0]:
        return rows
    start=2
    while store(rows[start][1]) and isinstance(rows[start][1][-1],ast.Constant):
        start+=1
    i=start
    seen=set()
    floor=lo[1]
    while (tag:=match(i,"if",(ast.Eq,ast.LtE))) and tag[0]==lo[0] and tag[1] not in seen:
        if tag[1]>hi[1]:
            return rows
        depth=1
        j=i+1
        while j<len(rows):
            head=rows[j][1][0]
            if depth==1 and head=='else':
                break
            depth+=(head=='if')-(head=='end')
            if not depth:
                return rows
            j+=1
        if j>=len(rows)-1:
            return rows
        leaf=rows[i+1:j]
        if (len(seen)>=3 and match(i,"if",ast.Eq) and floor<=tag[1]<=hi[1] and 1<=len(leaf)<=4
            and all(store(w) and all(isinstance(t,(ast.Name,ast.Load,ast.BinOp,ast.operator,ast.Constant))
                    and (not isinstance(t,ast.Name) or t.id in p.inputs) for t in ast.walk(w[-1]))
                    for _,w in leaf)):
            # Ensure this is a terminal chain with no common suffix.
            level=0
            for k in range(i,len(rows)-1):
                h=rows[k][1][0]
                level+=(h=='if')-(h=='end')
                if not level:
                    break
            if k!=len(rows)-2-len(seen) or level or any(w!=['end'] for _,w in rows[k+1:-1]):
                return rows
            replaced={tuple(w[:3]) for _,w in leaf}
            init=[r for r in rows[2:start] if tuple(r[1][:3]) not in replaced]
            # Every earlier arm implies the upper bound. Check it on
            # fallthrough before executing any later arm. The only effects
            # before rejection are constant writes rolled back by the VM.
            rest=rows[:1]+rows[2:i]+rows[1:2]+rows[j+1:k]+rows[k+1:-1]
            return [rows[i]]+init+leaf+[rows[j]]+rest+[rows[k],rows[-1]]
        if match(i,"if",ast.LtE):
            floor=max(floor, tag[1]+1)
        seen.add(tag[1])
        i=j+1
    return rows


def local_storage(body):
    """Reuse only scalar slots declared in the same lexical block.

    Every parent slot stays reserved until a complete child (including
    a loop and its latch) has finished. Within a loop each local is
    initialized on every iteration. Include assignment targets, index
    expressions and string operands such as dynamic loop bounds.
    """
    import heapq
    import re

    last = {}
    for idx, (_, row) in enumerate(body):
        for word in row:
            if isinstance(word, ast.AST):
                for n in ast.walk(word):
                    if isinstance(n, ast.Name):
                        last[n.id] = idx
            elif isinstance(word, str):
                for token in re.findall(r"\w+", word):
                    last[token] = idx
    reuse = {}
    pools = [[]]
    for idx, (_, row) in enumerate(body):
        op = row[0]
        if op in ("else", "done", "end") and len(pools) > 1:
            pools.pop()
        if op in ("if", "for", "while", "else"):
            pools.append([])
        if op in ("let", "var"):
            heap = pools[-1]
            if heap and heap[0][0] < idx:
                reuse[idx] = heapq.heappop(heap)[1]
            name = row[1]
            heapq.heappush(heap, (last.get(name, len(body)), name))
    return reuse
