"""Opt-in relational proofs for checked unsigned scalar lowering.

Uses affine integer expressions and optional quotient and field relations.
An operation contributes its checked range only *after* its own proof query.
No program-specific rules; unknown IR disables the pass for the remainder.
"""
import ast
from dataclasses import dataclass, field

MAX=(1 << 64)-1

class OutsideSubset(Exception):
    pass

def require(ok):
    if not ok:
        raise OutsideSubset()

@dataclass
class State:
    names: dict
    reach: object
    reads: dict = field(default_factory=dict)
    def fork(self):
        return State(self.names.copy(),self.reach,self.reads.copy())

class RelationalBounds:
    # Elapsed time depends on machine load and must never select ELF bytes.
    # Bound solver work per query, in a context local to this compilation.
    def __init__(self,program,*,work_limit=100000,max_queries=192,max_rows=768,
                 quotient_relations=False,extended_bounds=False):
        if type(quotient_relations) is not bool:
            raise ValueError("expected explicit quotient relations policy")
        if type(extended_bounds) is not bool or (extended_bounds and not quotient_relations):
            raise ValueError("extended bounds require quotient relations")
        try:
            import z3
        except ModuleNotFoundError as exc:
            if exc.name != 'z3':
                raise
            raise ValueError("relational bounds require z3-solver==4.13.4.0") from exc
        self.z=z3
        self.program=program
        self.quotient_relations=quotient_relations
        self.extended_bounds=extended_bounds
        self.members={}
        if extended_bounds and not any(a.alias for a in program.accounts.values()):
            from .field_ranges import FieldRanges
            self.members=FieldRanges(program).members
        self.ctx=z3.Context()
        self.work_limit=work_limit
        self.max_queries=max_queries
        self.max_rows=max_rows
        self.serial=self.rows=self.queries=0
        self.stack=[]
        self.candidates={}
        self.seen_nodes=set()
        self.proofs=[]
        self.unknown=0
        self.active=True
        self.state=State({},z3.BoolVal(True,ctx=self.ctx))
        for name,(_,kind) in program.inputs.items():
            if kind in ('u8','u32','u64'):
                self.state.names[name]=self.word(2**{'u8':8,'u32':32,'u64':64}[kind]-1)

    def fresh(self,kind):
        self.serial+=1
        if kind=='int':
            return self.z.Int(f'w{self.serial}',ctx=self.ctx)
        return self.z.Bool(f'b{self.serial}',ctx=self.ctx)

    def assume(self,x):
        self.state.reach=self.z.And(self.state.reach,x)

    def word(self,max_value=MAX):
        x=self.fresh('int')
        self.assume(self.z.And(x>=0,x<=max_value))
        return x

    def value(self,node):
        z=self.z
        if isinstance(node,ast.Constant):
            require(type(node.value) is int and 0<=node.value<=MAX)
            return z.IntVal(node.value,ctx=self.ctx)
        if isinstance(node,ast.Name):
            require(node.id in self.state.names)
            return self.state.names[node.id]
        if isinstance(node,ast.Attribute) and isinstance(node.value,ast.Name):
            a=self.program.accounts.get(node.value.id)
            require(a is not None and a.size is not None and node.attr in a.fields)
            _,kind=a.fields[node.attr]
            require(kind in ('u8','u32','u64'))
            key=node.value.id,node.attr
            if key in self.state.reads:
                return self.state.reads[key]
            value=self.word(2**{'u8':8,'u32':32,'u64':64}[kind]-1)
            # Share the symbolic value only. Account loads still execute.
            if key in self.members:
                self.state.reads[key]=value
            return value
        require(isinstance(node,ast.BinOp))
        # Evaluation order matches value() in the checked compiler.
        a,b=self.value(node.left),self.value(node.right)
        if isinstance(node.op,ast.Add):
            v=a+b
        elif isinstance(node.op,ast.Sub):
            v=a-b
        elif isinstance(node.op,ast.Mult) and (z.is_int_value(a) or z.is_int_value(b)):
            v=a*b
        elif (self.quotient_relations and isinstance(node.op,ast.BitOr)
              and isinstance(node.right,ast.Constant) and node.right.value==0
              and (self.extended_bounds or isinstance(node.left,ast.Constant) and node.left.value>0)):
            # The checked integer lowerer emits (divisor | 0) != 0
            # before a single-word division. Keep the runtime guard.
            return a
        elif self.quotient_relations and isinstance(node.op,(ast.Div,ast.Mod)):
            if self.extended_bounds and not isinstance(node.right,ast.Constant):
                # Both operands have already been evaluated. On successful
                # unsigned division a = q*b + r with b >= 1 and 0 <= r < b.
                # Overapproximate each result independently. Do not propose
                # removal of the divisor guard or infer a nonlinear identity.
                result=self.word()
                self.assume(z.And(b>0,result<=a))
                if isinstance(node.op,ast.Mod):
                    self.assume(result<b)
                return result
            require(isinstance(node.right,ast.Constant) and node.right.value>0)
            # The dividend is a nonnegative word after its own checks.
            # Z3 Int division therefore agrees with unsigned floor division.
            # Carry the expression to later queries without asking to
            # remove this operation's guard or adding any new assumption.
            return z.simplify(a/b if isinstance(node.op,ast.Div) else a%b)
        else:
            raise OutsideSubset()
        ok=z.And(v>=0,v<=MAX)
        # Record the antecedent BEFORE learning this very operation's
        # successful check. Subsequent operations may use its success.
        if node in self.seen_nodes:
            # Shared AST nodes may be evaluated more than once. A later
            # evaluation must never justify eliding the first check.
            self.candidates.pop(node,None)
        else:
            self.seen_nodes.add(node)
            self.candidates[node]=(self.state.reach,ok,self.line,ast.unparse(node))
        self.assume(ok)
        return z.simplify(v)

    def condition(self,test):
        require(isinstance(test,ast.Compare) and len(test.ops)==len(test.comparators)==1)
        a,b=self.value(test.left),self.value(test.comparators[0])
        op=type(test.ops[0])
        require(op in (ast.Lt,ast.LtE,ast.Gt,ast.GtE,ast.Eq,ast.NotEq))
        return {ast.Lt:lambda:a<b,ast.LtE:lambda:a<=b,ast.Gt:lambda:a>b,
                ast.GtE:lambda:a>=b,ast.Eq:lambda:a==b,ast.NotEq:lambda:a!=b}[op]()

    def join(self,entry,a,b):
        z=self.z
        pick=self.fresh('bool')
        # One selector chooses both reach and all phi-values. This represents
        # the union of incoming states, even if their formulas overlap.
        reach=z.Or(z.And(pick,a.reach),z.And(z.Not(pick),b.reach))
        names={}
        for name in entry.names:
            require(name in a.names and name in b.names)
            left,right=a.names[name],b.names[name]
            names[name]=left if z.eq(left,right) else z.If(pick,left,right)
        reads={k:v for k,v in a.reads.items() if k in b.reads and z.eq(v,b.reads[k])}
        return State(names,reach,reads)

    def before(self,row,line):
        self.candidates.clear()
        self.seen_nodes.clear()
        if not self.active:
            return
        self.rows+=1
        self.line=line
        if self.rows>self.max_rows:
            self.active=False
            return
        try:
            head=row[0]
            if head in ('let','var') and len(row)==4 and row[2]=='=':
                name=row[1]
                require(name not in self.state.names)
                self.state.names[name]=self.value(row[3])
            elif len(row)==3 and row[1]=='=' and head in self.state.names and head not in self.program.inputs:
                self.state.names[head]=self.value(row[2])
            elif head=='require' and len(row) in (2,4) and (len(row)==2 or row[2]=='else'):
                self.assume(self.condition(row[1]))
            elif head=='if' and len(row)==2:
                test=self.condition(row[1])
                entry=self.state.fork()
                self.stack.append((entry,test,None))
                self.assume(test)
            elif row==['else']:
                require(bool(self.stack))
                entry,test,first=self.stack[-1]
                require(first is None)
                self.stack[-1]=(entry,test,self.state)
                self.state=entry.fork()
                self.assume(self.z.Not(test))
            elif row==['end']:
                require(bool(self.stack))
                entry,test,first=self.stack.pop()
                if first is None:
                    first=self.state
                    self.state=entry.fork()
                    self.assume(self.z.Not(test))
                self.state=self.join(entry,first,self.state)
            elif len(row)==5 and row[1]=='.' and row[3]=='=':
                account=self.program.accounts.get(head)
                require(account is not None and account.size is not None and row[2] in account.fields
                        and account.fields[row[2]][1] in ('u8','u32','u64'))
                self.value(row[4])
                # A store follows evaluation of the entire RHS. Invalidate
                # every possible alias, including other roles and fields.
                self.state.reads.clear()
            else:
                raise OutsideSubset()
        except OutsideSubset:
            # Do not infer from a partial statement, or from any unknown
            # loop, call, write kind, type lowering or scope thereafter.
            self.candidates.clear()
            self.active=False

    def safe(self,node):
        if (not self.active or node not in self.candidates or
                self.queries>=self.max_queries or self.work_limit<=0):
            return False
        antecedent,valid,line,expr=self.candidates[node]
        self.queries+=1
        s=self.z.Solver(ctx=self.ctx)
        s.set(rlimit=self.work_limit,random_seed=0)
        s.add(antecedent,self.z.Not(valid))
        result=s.check()
        if result==self.z.unsat:
            self.proofs.append(dict(line=line,expression=expr,smt2=s.to_smt2()))
            return True
        if result==self.z.unknown:
            self.unknown+=1
        return False
