"""Check successful-path contracts over decoded Rootbit IR with Z3 integers."""
import ast
import operator
import z3 as z
from .language import check, expression, SPL, SPL22, address

MAX = 2**64-1
COMPARE = {ast.Eq:operator.eq, ast.NotEq:operator.ne, ast.Lt:operator.lt,
           ast.LtE:operator.le, ast.Gt:operator.gt, ast.GtE:operator.ge}


class VerificationError(ValueError):
    def __init__(self, result):
        self.result = result
        super().__init__(str(result))


class State:
    def __init__(self, program):
        self.p = program
        self.env, self.types, self.conditions = {}, {}, []
        self.calls = []
        self.quantities = []
        self.withheld = {}
        self.trace = []
        self.checked = 0
        self.obligations = []
        self.scopes = []
        for name, (_,kind) in program.inputs.items():
            self.declare(name,kind)
        for name, acc in program.accounts.items():
            for field, (_,kind) in acc.fields.items():
                self.declare(name+'.'+field,kind)
            for field in ('key','owner'):
                self.declare(name+'.'+field,'pubkey')
            if 'clockvar' in acc.flags:
                canonical = int.from_bytes(address('SysvarC1ock11111111111111111111111111111111'), byteorder='little')
                self.conditions.append(canonical == self.env[name + '.key'])
        self.initial = self.env.copy()
        keys = [self.env[k+'.key'] for k in program.accounts]
        if len(keys)>1:
            self.conditions.append(z.Distinct(*keys))

    def declare(self,name,kind):
        value=z.Int('in.'+name)
        self.env[name]=value
        self.types[name]=kind
        self.conditions.extend([value>=0,value<2**{'u32':32,'u8':8,'u64':64,'pubkey':256}[kind]])

    def fork(self):
        from copy import copy
        other=copy(self)
        for k in ('conditions','env','calls','quantities','withheld','trace','obligations','scopes'):
            setattr(other,k,getattr(self,k).copy())
        return other

    def bounded(self,x,maximum=MAX):
        self.conditions.extend([x>=0,x<=maximum])
        self.checked+=1
        return x

    def value(self,node,spec=False,old=False):
        if isinstance(node,ast.Constant) and type(node.value) is int:
            return z.IntVal(node.value)
        if isinstance(node,(ast.Name,ast.Attribute)):
            key=ast.unparse(node)
            env=self.initial if old else self.env
            check(key in env,'unsupported or unknown value '+key)
            return env[key]
        if isinstance(node,ast.Call) and not spec and isinstance(node.func,ast.Name):
            from .ratio import MODES, SCALE
            name=node.func.id
            args=[self.value(arg) for arg in node.args]
            if name in MODES and len(args)==3:
                a,b,d=args
                self.conditions.append(d>0)
                bias={'muldiv':0,'muldiv_up':d-1,'muldiv_strict':-1}[name]
                return self.bounded((a*b+bias)/d)
            if name in ('__rb17quot','__rb17remlo','__rb17remhi') and len(args)==4:
                lo,hi,dl,dh=args
                n=hi*(1<<64)+lo
                d=dh*(1<<64)+dl
                self.conditions.append(d>0)
                if name=='__rb17remhi':return (n%d)/(1<<64)
                return (n/d if name=='__rb17quot' else n%d)%(1<<64)
            if name=='pow_scaled' and len(args)==2:
                base,count=args
                self.conditions.extend([base<=SCALE,count<=65535])
                result=z.IntVal(SCALE)
                for _ in range(16):
                    result=z.If(count%2==1,result*base/SCALE,result)
                    base=base*base/SCALE
                    count=count/2
                return result
        if isinstance(node,ast.Call) and spec and isinstance(node.func,ast.Name):
            check(not node.keywords,'contract functions require positional arguments')
            fn=node.func.id
            if fn=='safe':
                check(len(node.args)==1 and not old,'safe expects an arithmetic expression')
                # Test definedness against the current constraints without assuming it.
                return z.If(self.safety(node.args[0])[1],1,0)
            if fn=='calls'  and not node.args:return z.IntVal(len(self.calls))
            check(len(node.args)==1,'expected one contract argument')
            arg=node.args[0]
            if fn=='old':
                check(not old and isinstance(arg,(ast.Name,ast.Attribute)),'old needs an entry value')
                return self.value(arg,True,True)
            check(isinstance(arg,ast.Name) and arg.id in self.p.accounts,'expected account name')
            if fn=='signed':return z.IntVal(int('signer' in self.p.accounts[arg.id].flags))
            if fn=='derived':return z.IntVal(int(any(k==arg.id for _,k,_ in self.p.pdas)))
        check(isinstance(node,ast.BinOp),'unsupported verification expression '+ast.unparse(node))
        x,y=self.value(node.left,spec,old),self.value(node.right,spec,old)
        if isinstance(node.op,ast.Add):v=x+y
        elif isinstance(node.op,ast.Sub):v=x-y
        elif isinstance(node.op,ast.Mult):v=x*y
        elif isinstance(node.op,(ast.BitAnd,ast.BitOr,ast.BitXor)):
            # Bitwise operators act on the low 64 bits, including in contracts.
            a,b=z.Int2BV(x,64),z.Int2BV(y,64)
            bits={ast.BitAnd:a & b,ast.BitOr:a | b,ast.BitXor:a ^ b}
            return z.BV2Int(bits[type(node.op)],is_signed=False)
        elif isinstance(node.op,(ast.Div,ast.Mod)):
            if spec:
                check(isinstance(node.right,ast.Constant) and node.right.value>0,
                      'use positive constant divisors in specifications')
                return x/y if isinstance(node.op,ast.Div) else x%y
            # Exact Euclidean quotient for nonnegative operands. Division by
            # zero and overflow abort the executable path before acceptance.
            q=z.FreshInt('quotient')
            self.conditions.extend([y>0,q>=0,q*y<=x,x<(q+1)*y])
            v=q if isinstance(node.op,ast.Div) else x-q*y
        else:raise ValueError('unsupported operator in verifier')
        return v if spec else self.bounded(v)

    def safety(self, node):
        if isinstance(node,(ast.Name,ast.Attribute,ast.Constant)):
            check(self.types.get(ast.unparse(node))!='pubkey','expected integer for safe')
            v=self.value(node,True)
            return v,z.And(v>=0,v<=MAX)
        check(isinstance(node,ast.BinOp),'safe expects integer arithmetic')
        a,sa=self.safety(node.left)
        b,sb=self.safety(node.right)
        op=type(node.op)
        check(op in (ast.Add,ast.Sub,ast.Mult,ast.Div,ast.Mod),'unsupported safe operator')
        v={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,
           ast.Div:operator.truediv,ast.Mod:operator.mod}[op](a,b)
        return v,z.And(sa,sb,v>=0,v<=MAX,b>0 if op in (ast.Div,ast.Mod) else True)

    def comparison(self,node,spec=False):
        check(isinstance(node,ast.Compare) and len(node.ops)==1,'expected one comparison')
        return COMPARE[type(node.ops[0])](self.value(node.left,spec),self.value(node.comparators[0],spec))

    def transfer(self,node):
        target,metas,payload=node.args
        program=self.p.accounts[target.id].target
        modern=program==address(SPL22)
        if not modern and program!=address(SPL):
            spec=getattr(self.p,'cpi_spec',None)
            check(isinstance(spec,dict) and set(spec)=={'program','metas','payload'},
                  'unsupported CPI target without exact interface')
            check(address(spec['program'])==program,'custom CPI target mismatch')
            check([ast.unparse(v) for v in metas.elts]==spec['metas'],'custom CPI permissions mismatch')
            check([ast.unparse(v) for v in payload.elts]==spec['payload'],'custom CPI payload mismatch')
            for arg in payload.elts:
                check(arg.func.id in ('u8','u64'),'unsupported custom argument')
                self.bounded(self.value(arg.args[0]),255 if arg.func.id=='u8' else MAX)
            changed=[]
            for m in metas.elts:
                if m.func.id in ('write','write_sign'):
                    account=m.args[0].id
                    for key,kind in self.types.items():
                        if key.startswith(account+'.') and key!=account+'.key':
                            changed.append(key)
                            self.env[key]=z.FreshInt('external')
                            self.conditions.extend([self.env[key]>=0,self.env[key]<2**{'pubkey':256,'u64':64,'u32':32,'u8':8}[kind]])
            self.calls.append(dict(operation='custom_interface',interface=spec,unconstrained=changed))
            return
        modes=[m.func.id for m in metas.elts]
        accounts=[m.args[0].id for m in metas.elts]
        args=payload.elts
        types=[a.func.id for a in args]
        tag=ast.unparse(args[0]) if args else ''
        def expect(name,flag):
            check(flag in self.p.accounts[name].flags,'unexpected CPI account type')
        def decimals(mint,index):
            d=self.value(args[index].args[0])
            self.conditions.extend([d>=0,d<=255])
            if modern:
                expect(mint,'mint2022')
                self.conditions.append(self.env[mint+'.decimals']==d)
        if modern and tag in ('u8(14)','u8(15)'):
            check(types==['u8','u64','u8'] and modes==['write','write','sign'],'invalid supply CPI')
            burn=tag=='u8(15)'
            mint,acct=accounts[:2][::-1] if burn else accounts[:2]
            expect(acct,'token2022')
            decimals(mint,2)
            self.conditions.append(self.env[acct+'.mint']==self.env[mint+'.key'])
            amount=args[1].args[0]
            delta=self.value(amount)*(-1 if burn else 1)
            for field in (acct+'.balance',mint+'.supply'):
                self.env[field]=self.bounded(self.env[field]+delta)
            self.calls.append(dict(program=target.id,operation='burn_checked' if burn else 'mint_to_checked',
                                   mint=mint,account=acct,authority=accounts[-1],amount=ast.unparse(amount)))
            return
        fee=0
        operation='transfer'
        if tag=='u8(3)' and not modern:
            check(types==['u8','u64'] and modes==['write','write','sign'],'invalid classic transfer')
            src,dst,auth=accounts
            amount=args[1].args[0]
        else:
            check(modes==['write','read','write','sign'],'extra accounts and hooks are unsupported')
            src,mint,dst,auth=accounts
            if modern and tag=='u8(26)':
                check(types==['u8','u8','u64','u8','u64'] and ast.unparse(args[1])=='u8(1)',
                      'invalid checked fee transfer')
                amount=args[2].args[0]
                decimals(mint,3)
                fee=self.value(args[4].args[0])
                operation='transfer_fee_checked'
            else:
                check(not modern and tag=='u8(12)' and types==['u8','u64','u8'],
                      'Token-2022 transfers require an explicit fee and no hooks')
                amount=args[1].args[0]
                operation='transfer_checked'
                decimals(mint,2)
            self.conditions.append(self.env[src+'.mint']==self.env[mint+'.key'])
        for acct in (src,dst):expect(acct,'token2022' if modern else 'token')
        check(src!=dst,'self-transfers are outside the token accounting model')
        if operation=='transfer_fee_checked':
            self.withheld[dst]=self.withheld.get(dst,0)+fee
            self.conditions.append(self.withheld[dst]<=MAX)
        n=self.value(amount)
        self.quantities.append(n)
        self.conditions.extend([self.env[src+'.mint']==self.env[dst+'.mint'],n>=fee])
        self.env[src+'.balance']=self.bounded(self.env[src+'.balance']-n)
        self.env[dst+'.balance']=self.bounded(self.env[dst+'.balance']+n-fee)
        self.calls.append(dict(program=target.id,operation=operation,source=src,destination=dst,
                               authority=auth,amount=ast.unparse(amount),fee=str(fee)))

    def step(self,row,line):
        head=row[0]
        if head=='require':
            self.conditions.append(self.comparison(row[1]))
        elif head=='prove':
            test=row[1]
            cond=self.comparison(test,True)
            witness=solve(self,cond)
            if witness is not None:
                raise VerificationError(dict(status='counterexample',line=line,property=ast.unparse(test),
                                             path=self.trace,inputs=witness))
            self.obligations.append(dict(line=line,expression=ast.unparse(test)))
        elif head in ('let','var'):
            self.env[row[1]]=self.value(row[3])
        elif head=='invoke':
            self.transfer(row[1])
        elif '=' in row:
            i=row.index('=')
            key=ast.unparse(expression(row[:i]))
            if self.types.get(key) == 'pubkey' and self.types.get(ast.unparse(row[i + 1])) != 'pubkey':
                check(False, 'expected pubkey')
            v=self.value(row[i+1])
            self.env[key]=self.bounded(v,255) if self.types.get(key)=='u8' else v
        else:raise ValueError('unsupported verification statement '+head)


def paths(program):
    from .ir import is_tail_store
    check(not any(is_tail_store(row) for _, row in program.body),
          "tail store verification is not supported")
    check(not any(row[0] == "__rbi_call" for _, row in program.body),
          "wide native verification is not supported")
    check(not any(row[0] == "__rbi_log64" for _, row in program.body),
          "log64 verification is not supported")
    check(not any(row[0] == "__rbi_zero_tail" for _, row in program.body),
          "zero_tail verification is not supported")
    check(not any(row[0] == "__rbi_close_owned" for _, row in program.body),
          "close_owned verification is not supported")
    check(not any("runtime_data" in a.flags for a in program.accounts.values()),
          "runtime_data verification is not supported")
    if any(row[0] in ("for", "while", "break") for _,row in program.body):
        raise ValueError("native loop verification is not supported")
    active=[State(program)]
    stack=[]
    for line,row in program.body[:-1]:
        head=row[0]
        if head=='if':
            other=[s.fork() for s in active]
            for branch,yes in [(active,True),(other,False)]:
                for s in branch:
                    s.scopes.append(set(s.env))
                    test=s.comparison(row[1])
                    s.conditions.append(test if yes else z.Not(test))
                    s.trace.append([line,yes])
            stack.append((other,None))
        elif head=='else':
            other,_=stack.pop()
            stack.append(([],active))
            active=other
        elif head=='end':
            other,done=stack.pop()
            active.extend(other if done is None else done)
            for s in active:
                visible=s.scopes.pop()
                s.env={k:v for k,v in s.env.items() if k in visible}
        else:
            for s in active:s.step(row,line)
        check(len(active)+sum(len(a)+len(b or []) for a,b in stack)<=64,'verification path limit')
    return active


def solve(s,goal=None):
    solver=z.Solver()
    solver.set(timeout=4000)
    solver.add(*s.conditions)
    if goal is not None:solver.add(z.Not(goal))
    status=solver.check()
    if status==z.unknown:
        raise VerificationError(dict(status='inconclusive',reason=solver.reason_unknown(),path=s.trace))
    if status==z.unsat:return None
    model=solver.model()
    return {k:str(model.eval(x,model_completion=True)) for k,x in s.initial.items()}


def token_accounting(state):
    """Prove a separate balance equation for each mint on this accepting path."""
    if not state.calls or any(c['operation']=='custom_interface' for c in state.calls):
        return []
    tokens=[name for name,a in state.p.accounts.items() if a.flags & {'token','token2022'}]
    mints=[name for name,a in state.p.accounts.items() if 'mint2022' in a.flags]
    reports=[]
    for account in tokens:
        mint=state.initial[account+'.mint']
        delta=sum(z.If(state.initial[t+'.mint']==mint,
                       state.env[t+'.balance']-state.initial[t+'.balance']+state.withheld.get(t,0),0)
                  for t in tokens)
        supply=sum(z.If(state.initial[m+'.key']==mint,
                        state.env[m+'.supply']-state.initial[m+'.supply'],0) for m in mints)
        witness=solve(state,delta==supply)
        if witness is not None:
            raise VerificationError(dict(status='counterexample',property='token accounting',
                                         account=account,path=state.trace,inputs=witness))
        reports.append(dict(mint_of=account,status='proved',
                            equation='balance delta + withheld delta = supply delta'))
    return reports


def verify(program):
    check(program.contracts or any(row[0]=='prove' for _,row in program.body),'verification needs a contract or prove statement')
    check(not program.functions,'inline functions before SMT verification')
    results=[]
    for state in paths(program):
        if solve(state) is None:continue
        for line,kind,test in program.contracts:
            condition=state.comparison(test,True)
            witness=solve(state,condition)
            if witness is not None:
                raise VerificationError(dict(status='counterexample',line=line,property=ast.unparse(test),
                                             path=state.trace,inputs=witness))
        results.append(dict(token_accounting=token_accounting(state),proofs=state.obligations,branches=state.trace,transfers=state.calls,checked_ranges=state.checked))
    if results and not program.contracts and not any(r['proofs'] for r in results):
        raise VerificationError(dict(status='inconclusive',reason='no reachable proof obligations'))
    if not results:raise VerificationError(dict(status='inconclusive',reason='no accepting paths'))
    return dict(status='proved',solver=z.get_version_string(),program=program.name,
                scope='Successful IR paths with checked integers and modeled token CPI effects',
                assumptions=['Distinct accounts, valid declared layouts, signer and PDA checks by the runtime and compiler',
                             'Successful standard token operations, explicit withheld fees, no hooks or other extension effects',
                             'Custom callees match declared interfaces only. No guarantee of availability or callee internals'],
                properties=[dict(line=i,kind=k,expression=ast.unparse(t)) for i,k,t in program.contracts],
                accepting_paths=results)


def verify_settlement(program, legs):
    """Check ordered classic SPL transfers, owner authority and net token effects.

    legs contains (source, destination, authority, amount expression) in CPI order.
    Amounts must match normalized source expressions, not algebraic equivalents.
    """
    check(not program.functions, 'inline functions before settlement verification')
    check(len(legs)>=2, 'settlement needs at least two legs')
    reports=[]
    for state in paths(program):
        if solve(state) is None:
            continue
        check(len(state.calls)==len(legs),'settlement leg count mismatch')
        deltas={name:0 for name,acct in program.accounts.items() if 'token' in acct.flags}
        goals=[]
        for call,(src,dst,auth,amount) in zip(state.calls,legs):
            check(call['operation'] in ('transfer','transfer_checked') and
                  (call['source'],call['destination'],call['authority'],call['amount'])==
                  (src,dst,auth,amount) and src!=dst,'settlement route mismatch')
            goals.append(state.initial[src+'.authority']==state.initial[auth+'.key'])
        for (src,dst,_,_),quantity in zip(legs,state.quantities):
            deltas[src]-=quantity
            deltas[dst]+=quantity
            goals.append(quantity>0)
        for account,delta in deltas.items():
            key=account+'.balance'
            goals.append(state.env[key]==state.initial[key]+delta)
        witness=solve(state,z.And(*goals))
        if witness is not None:
            raise VerificationError(dict(status='counterexample',path=state.trace,inputs=witness))
        reports.append(dict(branches=state.trace,legs=len(legs),accounts=sorted(deltas)))
    check(reports,'no accepting settlement paths')
    return dict(status='proved',accepting_paths=reports,
                scope='Ordered positive owner-authorized classic SPL transfers and net changes on successful IR paths with distinct accounts, valid layouts and runtime signer checks')
