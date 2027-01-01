"""Bounded symbolic execution of checked Rootbit programs.

Predicated control flow shares expressions between iterations. The native
IR adapter handles bounded loops and tail writes. The typed entry point
also retains u128 operands, named record groups and owner replies before
integer lowering. It takes the ordinary checked frontend as a prerequisite.
All results are relative to the decoded account ABI, checked integer and
CPI semantics. Constructing a trace by itself proves no postcondition.
"""
import ast
import re
from dataclasses import dataclass
import z3 as z

from .language import check, expression, META, SIZES, MAX_ACCOUNT_DATA
from .verify import State, COMPARE, VerificationError, solve

TRUE = z.BoolVal(True)
ZERO = z.IntVal(0)
WIDTH = dict(SIZES,u16=2,u128=16)
MAX_DATA = MAX_ACCOUNT_DATA


def both(a,b):
    return b if z.is_true(a) else a if z.is_true(b) else z.And(a,b)


def invert(a):
    return z.BoolVal(False) if z.is_true(a) else TRUE if z.is_false(a) else z.Not(a)


def merge(c,a,b):
    if z.is_true(c) or z.eq(a,b):
        return a
    return b if z.is_false(c) else z.If(c,a,b)


@dataclass(slots=True)
class Event:
    op: str
    name: str
    line: int
    path: object
    loops: tuple
    value: object
    offset: object = None
    before: object = None
    after: object = None


def read_bytes(mem,index,size):
    # Arbitrary integers modulo 256 represent every possible byte array.
    return z.Sum([z.Select(mem,index+j)%256 * (1<<(8*j)) for j in range(size)])


def write_bytes(mem,index,value,size):
    for j in range(size):
        mem = z.Store(mem,index+j,(value/(1<<(8*j)))%256)
    return mem


def tree(records):
    def block(i):
        out = []
        while i<len(records):
            line,op,*args = records[i]
            if op in ("else","end","done"):
                break
            i += 1
            if op=="if":
                a,i = block(i)
                b = []
                if i<len(records) and records[i][1]=="else":
                    b,i = block(i+1)
                check(i<len(records) and records[i][1]=="end","expected end")
                i += 1
                args.extend([a,b])
            if op in ("for","while"):
                body,i = block(i)
                check(i<len(records) and records[i][1]=="done","expected done")
                i += 1
                args.append(body)
            out.append((line,op,*args))
        return out,i
    rows,end = block(0)
    check(end==len(records),"unexpected end of block")
    return rows


def ir_body(program):
    for line,row in program.body[:-1]:
        head = row[0]
        if head in ("else","end","done","break"):
            yield line,head
        elif head in ("require","if","prove"):
            yield line,head,row[1]
        elif head in ("let","var"):
            yield line,head,row[1],"u64",row[3]
        elif head in ("for","while"):
            check(len(row) in (7,9) and row[2:6]==["in","0",".","."],"invalid loop")
            yield line,head,row[1],None if len(row)==7 else row[6],int(row[-1])
        elif "=" in row:
            i = row.index("=")
            lhs = expression(row[:i])
            if isinstance(lhs,ast.Call):
                check(isinstance(lhs.func,ast.Name) and lhs.func.id=="__rbi_store64" and
                      len(lhs.args)==2 and not lhs.keywords,"unmodeled store")
                yield line,"store64",*lhs.args,row[i+1]
            else:
                yield line,"set",ast.unparse(lhs),None,row[i+1]
        else:
            raise ValueError("unsupported bounded IR statement "+head)


def typed_body(source):
    expr = lambda s:ast.parse(s,mode="eval").body
    records = []
    for line,raw in enumerate(source.splitlines(),1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith(("program ","input ","account ","checked ","ensures ","invariant ")):
            check(not records,"late declaration")
            continue
        if s in ("else","end","done","break","accept"):
            records.append((line,s))
        elif s.startswith("for "):
            m = re.fullmatch(r"for (\w+) in 0\.\.(?:(\d+)|len\((\w+)\)|(\w+) limit (\d+))",s)
            check(m,"expected a statically bounded loop")
            records.append((line,"for",m[1],m[3] or m[4],int(m[2] or m[5] or 0)))
        elif s.startswith(("require ","if ","prove ")):
            op,value = s.split(" ",1)
            records.append((line,op,expr(value.rsplit(" else ",1)[0])))
        elif s.startswith("invoke("):
            records.append((line,"invoke",expr(s)))
        elif s.startswith("store64("):
            call = expr(s)
            check(len(call.args)==3 and not call.keywords,"invalid store")
            records.append((line,"store64",*call.args))
        else:
            m = re.fullmatch(r"(?:(let|var) )?([\w.]+)(?::(u8|u16|u32|u64|u128|pubkey))? = (.+)",s)
            check(m,"unsupported typed statement at "+str(line))
            records.append((line,m[1] or "set",m[2],m[3],expr(m[4])))
    check(records and records[-1][1]=="accept","expected final accept")
    return tree(records[:-1])


class Trace(State):
    def __init__(self,p,*,source=None,owner_reply=None):
        self.p,self.typed,self.owner_reply = p,source is not None,owner_reply
        self.env,self.types,self.conditions,self.events = {},{},[],[]
        self.obligations,self.calls,self.trace,self.scopes = [],[],[],[]
        self.checked,self.path,self.loops,self.line = 0,TRUE,(),0
        self.memory,self.layout,self.prefix,self.roles = {},{},{},{}
        self.active,self.group_name,self.group_size = {},None,0
        self.guard_sites,self.guard_kinds = [],[]
        self.program_id = self.symbol("@program","pubkey")
        self.mutations = {}
        self.budget = 300000
        self.wire = z.FreshConst(z.ArraySort(z.IntSort(),z.IntSort()),"wire")
        self.wire_len = self.symbol("@wire_length","u64")
        self.slot = self.symbol("@clock","u64")
        check(not p.pdas and not p.functions,"unsupported PDA or function in bounded verifier")
        if p.remaining:
            check(p.remaining[2]=="owned_group" and len(p.group)==1,"expected one owned group")
            self.group_name,self.group_size,_ = p.remaining
            self.group_role = next(iter(p.group))
            self.length = self.symbol("@count","u64")
            self.guard(self.length<=self.group_size)
        if self.typed:
            # The checked frontend validates declarations and permissions.
            # Preserve original names, offsets and widths before lowering.
            self.source_layout(source)
        else:
            check(not p.group,"use typed execution for grouped loops")
            self.guard(self.wire_len>=p.input_size)
            for key,(at,kind) in p.inputs.items():
                self.input(key,at,kind)
            for key,a in p.accounts.items():
                check(not a.alias and not a.target and not a.interface and
                      a.flags<={"owned","prefix","mut","signer"},"unsupported account mode")
                self.account(key,a,[(k,off-88,t) for k,(off,t) in a.fields.items()])
        fixed = [self.env[k+".key"] for k in p.accounts]
        if len(fixed)>1:
            self.guard(z.Distinct(*fixed))
        if self.group_name:
            previous = list(fixed)
            for i in range(self.group_size):
                key = self.env[f"{self.group_role}[{i}].key"]
                self.guard(z.Implies(i<self.length,z.And(*(key!=k for k in previous))))
                previous.append(key)
        self.initial = self.env.copy()
        self.entry_memory = self.memory.copy()
        self.setup = len(self.conditions)

    def source_layout(self,source):
        for raw in source.splitlines():
            line = raw.strip()
            if line.startswith("input "):
                off = 0
                for f in line.split()[1:]:
                    key,kind = f.split(":")
                    self.input(key,off,kind)
                    off += WIDTH[kind]
                self.guard(self.wire_len>=off)
            if not line.startswith("account "):
                continue
            tokens = line.split()
            group = tokens[1]==self.group_name
            key = self.group_role if group else tokens[1]
            acc = self.p.group[key] if group else self.p.accounts[key]
            check(not acc.alias and not acc.interface and not acc.target and
                  acc.flags<={"owned","prefix","mut","signer","pinned"},"unsupported account mode")
            layout,off = [],0
            for f in tokens:
                if ":" not in f:
                    continue
                name,kind = f.split(":")
                layout.append((name,off,kind))
                off += int(kind[6:]) if kind.startswith("opaque") else WIDTH[kind]
            if layout:
                check(off==(acc.size if acc.size is not None else acc.minimum),"field layout mismatch "+key)
            if group:
                for i in range(self.group_size):
                    self.account(f"{key}[{i}]",acc,layout)
            else:
                self.account(key,acc,layout)
        check(set(self.p.accounts)<=self.roles.keys(),"missing source account")

    def symbol(self,key,kind):
        x = z.FreshInt(key)
        self.types[key] = kind
        self.env[key] = x
        self.guard(z.And(x>=0,x<1<<(8*WIDTH[kind])))
        return x

    def input(self,key,at,kind):
        self.types[key] = kind
        self.env[key] = read_bytes(self.wire,z.IntVal(at),WIDTH[kind])

    def account(self,key,acc,layout):
        self.roles[key] = acc
        self.layout[key] = {name:(at,t) for name,at,t in layout}
        base = acc.minimum if "prefix" in acc.flags else (acc.size or 0)
        self.prefix[key] = base
        for field in ("key","owner","size","lamports"):
            self.symbol(key+"."+field,META[field][1])
        if "owned" in acc.flags:
            self.guard(self.env[key+".owner"]==self.program_id)
        if acc.pinned:
            self.guard(self.env[key+".key"]==int.from_bytes(acc.pinned,"little"))
        size = self.env[key+".size"]
        self.guard(z.And(size>=base,size<=MAX_DATA))
        if acc.size is not None and "prefix" not in acc.flags:
            self.guard(size==acc.size)
        mem = z.FreshConst(z.ArraySort(z.IntSort(),z.IntSort()),key)
        for name,at,kind in layout:
            if kind.startswith("opaque"):
                continue
            v = self.symbol(key+"."+name,kind)
            if "prefix" in acc.flags:
                mem = write_bytes(mem,z.IntVal(at-base),v,WIDTH[kind])
        self.memory[key] = mem

    def guard(self,test,kind="setup"):
        self.guard_kinds.append(kind)
        self.conditions.append(test if z.is_true(self.path) else z.Implies(self.path,test))
        self.guard_sites.append((self.line,self.loops))
        self.checked += 1

    def event(self,op,name,v,**kwargs):
        self.events.append(Event(op,name,self.line,self.path,self.loops,v,**kwargs))

    def role(self,key):
        return self.active.get(key,key)

    def key(self,name):
        role,sep,field = name.partition(".")
        return self.role(role)+sep+field

    def fit(self,v,kind):
        self.guard(z.And(v>=0,v<1<<(8*WIDTH[kind])),"arithmetic")
        return v

    @property
    def ok(self):
        return z.And(*self.conditions)


    def put(self,key,value,kind=None,table="env"):
        target = getattr(self,table)
        self.mutations.setdefault((table,key),(target.get(key),self.types.get(key)))
        target[key] = value
        if kind:
            self.types[key] = kind

    def scope(self,body,condition,index=None):
        # Restore just the bindings touched in this scope. Locals die at
        # block exit, external variables and byte arrays get a join below.
        previous,path = self.mutations,self.path
        self.mutations,self.path = {},both(path,condition)
        if index:
            check(index[0] not in self.env,"shadowed loop index")
            self.put(index[0],z.IntVal(index[1]),"u64")
        live = self.run(body)
        changed = {}
        for (table,key),(old,kind) in self.mutations.items():
            target = getattr(self,table)
            if old is None:
                del target[key]
                self.types.pop(key,None)
            else:
                changed[table,key] = target[key]
                target[key] = old
                if table=="env":
                    self.types[key] = kind
        self.mutations,self.path = previous,path
        return changed,live

    def join(self,test,yes,no):
        for table,k in yes.keys()|no.keys():
            old = getattr(self,table)[k]
            result = merge(test,yes.get((table,k),old),no.get((table,k),old))
            self.put(k,result,table=table)

    def term(self,n):
        if isinstance(n,ast.Constant) and type(n.value) is int:
            check(0<=n.value<1<<(128 if self.typed else 64),"invalid unsigned literal")
            return z.IntVal(n.value),"u128" if n.value>=1<<64 else "u64"
        if isinstance(n,(ast.Name,ast.Attribute)):
            name = self.key(n.id if isinstance(n,ast.Name) else ast.unparse(n))
            check(name in self.env,"unknown symbolic field "+name)
            return self.env[name],self.types[name]
        if isinstance(n,ast.BinOp):
            x,a = self.term(n.left)
            y,b = self.term(n.right)
            check("pubkey" not in (a,b),"key arithmetic")
            kind = "u128" if "u128" in (a,b) else "u64"
            if isinstance(n.op,ast.Add):
                v = x+y
            elif isinstance(n.op,ast.Sub):
                v = x-y
            elif isinstance(n.op,ast.Mult):
                v = x*y
            elif isinstance(n.op,(ast.Div,ast.Mod)):
                self.guard(y>0,"arithmetic")
                v = x/y if isinstance(n.op,ast.Div) else x%y
            elif isinstance(n.op,(ast.BitAnd,ast.BitOr,ast.BitXor)):
                l,r = z.Int2BV(x,8*WIDTH[kind]),z.Int2BV(y,8*WIDTH[kind])
                v = z.BV2Int({ast.BitAnd:l&r,ast.BitOr:l|r,ast.BitXor:l^r}[type(n.op)])
            else:
                raise ValueError("unsupported numeric operator")
            return self.fit(v,kind),kind
        check(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and
              not n.keywords,"unsupported expression")
        f,args = n.func.id,n.args
        if f in ("u64","u128") and len(args)==1:
            return self.fit(self.term(args[0])[0],f),f
        if f=="len" and len(args)==1 and args[0].id==self.group_name:
            return self.length,"u64"
        if f=="clock_slot" and not args:
            return self.slot,"u64"
        if f=="wire_len" and not args:
            return self.wire_len,"u64"
        if f in ("wire8","wire64") and len(args)==1:
            off = self.term(args[0])[0]
            width = 1 if f=="wire8" else 8
            self.guard(z.And(off>=0,off+width<=self.wire_len),"read")
            return read_bytes(self.wire,off,width),"u64"
        if f in ("load8","load16","load32","load64","is_zero","key_matches","key_word","data_len"):
            role = self.role(args[0].id)
            if f=="data_len" and len(args)==1:
                return self.env[role+".size"],"u64"
            if f=="key_word" and len(args)==2:
                i = args[1].value
                check(0<=i<4,"key word index")
                return self.env[role+".key"]/(1<<(64*i))%(1<<64),"u64"
            check("prefix" in self.roles[role].flags,"raw reads require a prefix layout")
            off = self.term(args[1])[0]
            width = (args[2].value if f=="is_zero" else
                     32 if f=="key_matches" else int(f[4:])//8)
            check(1<=width<=256 and len(args)==(3 if f in ("key_matches","is_zero") else 2),
                  "invalid raw read")
            self.guard(z.And(off>=0,off+width<=self.env[role+".size"]),"read")
            v = read_bytes(self.memory[role],off-self.prefix[role],width)
            if f=="key_matches":
                v = z.If(v==self.env[self.role(args[2].id)+".key"],1,0)
            elif f=="is_zero":
                v = z.If(v==0,1,0)
            return v,"u64"
        raise ValueError("unsupported bounded function "+f)

    def test(self,node):
        check(isinstance(node,ast.Compare) and len(node.ops)==1 and
              type(node.ops[0]) in COMPARE,"expected binary comparison")
        return COMPARE[type(node.ops[0])](self.term(node.left)[0],self.term(node.comparators[0])[0])

    def store(self,region,offset,rhs):
        check(isinstance(region,ast.Call) and region.func.id=="tail" and
              len(region.args)==1 and not region.keywords,"expected tail")
        key = self.role(region.args[0].id)
        check({"prefix","owned","mut"}<=self.roles[key].flags,"tail requires writable owned prefix")
        off = self.term(offset)[0]
        value = self.fit(self.term(rhs)[0],"u64")
        self.guard(z.And(off>=0,off+8<=self.env[key+".size"]-self.prefix[key]),"write")
        old = self.memory[key]
        new = write_bytes(old,off,value,8)
        self.put(key,new,table="memory")
        self.event("store64",key,value,offset=off,before=old,after=new)

    def invoke(self,node):
        from .language import address, SPL, SPL22
        from .owner_call import binding, prefix_words
        check(not self.calls and not self.loops and z.is_true(self.path) and
              len(node.args)==3 and not node.keywords,"expected one unconditional owner call")
        target,accounts,payload = node.args
        program,writer,field = binding(target,accounts)
        check(self.roles[writer].flags=={"mut","prefix"} and
              "owned" in self.roles[field.value.id].flags and not self.roles[program].flags,
              "invalid owner roles")
        key = self.env[program+".key"]
        def check_cpi(pred):
            self.guard(pred,"cpi")
        check_cpi(self.term(field)[0]==self.env[writer+".key"])
        check_cpi(self.env[writer+".owner"]==key)
        check_cpi(z.And(key!=self.program_id,key!=int.from_bytes(address(SPL),"little"),
                         key!=int.from_bytes(address(SPL22),"little")))
        tail = prefix_words(payload.elts[-1])
        check(tail and all(a.func.id=="u64" for a in payload.elts[:-1]),"unsupported owner payload")
        count = self.term(tail[0])[0]
        check_cpi(z.And(count>=0,count<=len(tail)-1))
        status,reported = z.FreshInt("status"),z.FreshInt("returned_length")
        check_cpi(status==0)
        self.calls.append(dict(operation="owner_program",program=program,writer=writer,
                          roles=ast.unparse(accounts),count=count,status=status,reported=reported,
                          fixed=tuple(self.term(a)[0] for a in payload.elts[:-1]),
                          words=tuple(self.term(a)[0] for a in tail[1:])))
        for name in ("owner","size","lamports"):
            k = writer+"."+name
            self.put(k,self.fit(z.FreshInt(k),self.types[k]))
        if self.owner_reply != (program,writer):
            check_cpi(self.env[writer+".owner"]==key)
        size = self.env[writer+".size"]
        check_cpi(z.And(size==reported,size>=self.prefix[writer],size<=MAX_DATA))
        reply = z.FreshConst(self.memory[writer].sort(),"reply")
        self.put(writer,reply,table="memory")
        for name,(at,kind) in self.layout[writer].items():
            if not kind.startswith("opaque"):
                self.put(writer+"."+name,read_bytes(reply,z.IntVal(at-self.prefix[writer]),WIDTH[kind]))
        self.event("invoke",writer,reply)

    def repeat(self,idx,stop,limit,body):
        group = stop is not None and stop==self.group_name
        if group:
            limit,bound = self.group_size,self.length
            check(not self.active,"nested groups")
        elif stop is not None:
            bound = self.env[self.key(stop)]
            self.guard(z.And(bound>=0,bound<=limit),"bound")
        check(0<limit<=self.budget,"bounded verification expansion limit")
        alive = TRUE
        for i in range(limit):
            self.budget -= 1
            check(self.budget>=0,"bounded verification expansion limit")
            if group:
                self.active[self.group_role] = f"{self.group_role}[{i}]"
            gate = alive if stop is None else both(alive,i<bound)
            self.loops += (i,)
            writes,cont = self.scope(body,gate,(idx,i))
            self.loops = self.loops[:-1]
            self.join(gate,writes,{})
            if group:
                self.active.clear()
            alive = both(alive,cont)
            if z.is_false(alive):
                break

    def run(self,rows):
        for pos,(line,op,*args) in enumerate(rows):
            self.line = line
            self.budget -= 1
            check(self.budget>=0,"bounded verification expansion limit")
            if op in ("let","var","set"):
                name,kind,node = args
                key = self.key(name)
                check((key in self.env)==(op=="set"),"invalid declaration or assignment "+key)
                v,actual = self.term(node)
                expected = kind or self.types.get(key,actual)
                check((actual=="pubkey")==(expected=="pubkey"),"invalid pubkey expression")
                if actual!=expected:
                    self.fit(v,expected)
                self.event(op,key,v,before=self.env.get(key))
                self.put(key,v,expected)
                if "." in key:
                    role,field = key.split(".")
                    a = self.roles[role]
                    check("mut" in a.flags and
                          "owned" in a.flags and field in self.layout[role],"invalid write")
                    if "prefix" in a.flags:
                        at,t = self.layout[role][field]
                        self.put(role,write_bytes(self.memory[role],z.IntVal(at-self.prefix[role]),v,WIDTH[t]),
                                 table="memory")
            elif op=="if":
                c = self.test(args[0])
                yes,y = self.scope(args[1],c)
                no,n = self.scope(args[2],invert(c))
                self.join(c,yes,no)
                live = merge(c,y,n)
                if not z.is_true(live):
                    rest,continued = self.scope(rows[pos+1:],live)
                    self.join(live,rest,{})
                    return both(live,continued)
            elif op=="break":
                check(self.loops,"break outside loop")
                return z.BoolVal(False)
            elif op in ("for","while"):
                self.repeat(*args)
            elif op=="require":
                c = self.test(args[0])
                self.guard(c,"require")
                self.event("require","",c)
            elif op=="prove":
                c = self.comparison(args[0],True)
                witness = solve(self,z.Implies(self.path,c))
                prop = ast.unparse(args[0])
                if witness is not None:
                    raise VerificationError(dict(status="counterexample",line=line,property=prop,
                                                 iteration=self.loops,inputs=witness))
                if solve(self,z.Not(self.path)) is not None:
                    self.obligations.append(dict(line=line,expression=prop,iteration=self.loops))
            elif op=="store64":
                self.store(*args)
            elif op=="invoke":
                self.invoke(*args)
            else:
                raise ValueError("unsupported symbolic operation "+op)
        return TRUE


def ir_paths(program):
    trace = Trace(program)
    trace.run(tree(list(ir_body(program))))
    return [trace]


def execute(source,*,owner_reply=None,frontend=None):
    """Build the typed successful transition with the ordinary compiler frontend."""
    from hashlib import sha256
    from .ir import encode_typed
    from .language import Program
    from .owner_call import reply_policy
    blob,_ = encode_typed(source,**(frontend or {}))
    program = Program(blob)
    check(program.checked_integers,"typed execution requires checked integers")
    if owner_reply is not None:
        reply_policy(program,owner_reply)
    trace = Trace(program,source=source,owner_reply=owner_reply)
    trace.ir_sha256 = sha256(blob).hexdigest()
    trace.run(typed_body(source))
    return trace
