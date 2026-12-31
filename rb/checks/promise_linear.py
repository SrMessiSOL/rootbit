"""Conservative linear-integer abstraction of bit-vector proof goals.

Every concrete valuation extends to a valuation of the abstraction.
Unsupported terms become unconstrained values of the correct sort/range.
Only UNSAT is usable; SAT/UNKNOWN are not machine counterexamples or proofs.
No program name, source shape, selector or compiler metadata is consulted.
"""
import z3 as z


class IntegerAbstraction:
    def __init__(self):
        self.memo={}
        self.constraints=[]

    def fresh(self,bits):
        value=z.FreshInt("word")
        self.constraints.extend((value>=0,value<2**bits))
        return value

    def wrapping(self,term,bits):
        result=self.fresh(bits)
        carry=z.FreshInt("carry")
        self.constraints.append(term==result+(2**bits)*carry)
        return result

    def extract(self,value,hi,lo,width):
        result=self.fresh(hi-lo+1)
        low=self.fresh(lo) if lo else z.IntVal(0)
        high=self.fresh(width-hi-1) if width>hi+1 else z.IntVal(0)
        self.constraints.append(value==low+(2**lo)*result+(2**(hi+1))*high)
        return result

    def term(self,expr):
        key=expr.get_id()
        if key in self.memo:return self.memo[key]
        if not (z.is_bool(expr) or z.is_bv(expr)):
            raise ValueError("not a Boolean or bit-vector goal")
        v=self.translate(expr)
        self.memo[key]=v
        return v

    def translate(self,e):
        if z.is_true(e):return z.BoolVal(True)
        if z.is_false(e):return z.BoolVal(False)
        if z.is_bv_value(e):return z.IntVal(e.as_long())
        k=e.decl().kind()
        children=e.children()
        if z.is_bool(e):
            if k in (z.Z3_OP_AND,z.Z3_OP_OR):
                return (z.And if k==z.Z3_OP_AND else z.Or)(*[self.term(c) for c in children])
            if k==z.Z3_OP_NOT:return z.Not(self.term(children[0]))
            if k==z.Z3_OP_IMPLIES:return z.Implies(*map(self.term,children))
            if k==z.Z3_OP_XOR:return z.Xor(*map(self.term,children))
            if k in (z.Z3_OP_EQ,z.Z3_OP_DISTINCT) and all(z.is_bv(c) or z.is_bool(c) for c in children):
                values=list(map(self.term,children))
                return values[0]==values[1] if k==z.Z3_OP_EQ else z.Distinct(*values)
            if k==z.Z3_OP_ITE:return z.If(*map(self.term,children))
            comparisons={z.Z3_OP_ULT:lambda a,b:a<b,z.Z3_OP_ULEQ:lambda a,b:a<=b,
                         z.Z3_OP_UGT:lambda a,b:a>b,z.Z3_OP_UGEQ:lambda a,b:a>=b,
                         z.Z3_OP_SLT:lambda a,b:a<b,z.Z3_OP_SLEQ:lambda a,b:a<=b,
                         z.Z3_OP_SGT:lambda a,b:a>b,z.Z3_OP_SGEQ:lambda a,b:a>=b}
            if k in comparisons:
                a,b=map(self.term,children)
                if k in (z.Z3_OP_SLT,z.Z3_OP_SLEQ,z.Z3_OP_SGT,z.Z3_OP_SGEQ):
                    bits=children[0].size()
                    def signed(x):return z.If(x<2**(bits-1),x,x-2**bits)
                    a,b=signed(a),signed(b)
                return comparisons[k](a,b)
            return z.FreshBool("opaque_predicate")
        bits=e.size()
        if k==z.Z3_OP_ITE:return z.If(*map(self.term,children))
        if k==z.Z3_OP_ZERO_EXT:return self.term(children[0])
        if k==z.Z3_OP_SIGN_EXT:
            a=children[0]
            v=self.term(a)
            return z.If(v<2**(a.size()-1),v,v+2**bits-2**a.size())
        if k==z.Z3_OP_CONCAT:
            result=z.IntVal(0)
            for c in children:result=result*2**c.size()+self.term(c)
            return result
        if k==z.Z3_OP_EXTRACT:
            hi,lo=e.decl().params()
            return self.extract(self.term(children[0]),hi,lo,children[0].size())
        if k in (z.Z3_OP_BADD,z.Z3_OP_BSUB,z.Z3_OP_BNEG,z.Z3_OP_BNOT):
            values=list(map(self.term,children))
            if k==z.Z3_OP_BADD:term=z.Sum(*values)
            elif k==z.Z3_OP_BSUB:term=values[0]-values[1]
            elif k==z.Z3_OP_BNEG:term=-values[0]
            else:return 2**bits-1-values[0]
            return self.wrapping(term,bits)
        if k==z.Z3_OP_BMUL and len(children)==2:
            a,b=children
            if z.is_bv_value(b):a,b=b,a
            if z.is_bv_value(a):
                return self.wrapping(a.as_long()*self.term(b),bits)
        if k in (z.Z3_OP_BSHL,z.Z3_OP_BLSHR) and z.is_bv_value(children[1]):
            count=children[1].as_long()
            if count>=bits:return z.IntVal(0)
            a=self.term(children[0])
            if count==0:return a
            if k==z.Z3_OP_BSHL:return self.wrapping(a*2**count,bits)
            return self.extract(a,bits-1,count,bits)
        # Other bitwise/nonlinear operations have no assumed relation to
        # their operands. An abstract SAT result cannot establish anything.
        return self.fresh(bits)


def abstract_unsat(goal,timeout=5000):
    """Return true only for a proved UNSAT overapproximation."""
    bridge=IntegerAbstraction()
    try:
        translated=bridge.term(goal)
    except (ValueError,RecursionError,z.Z3Exception):
        return False
    solver=z.SolverFor("QF_LIA")
    solver.set(timeout=timeout)
    solver.add(*bridge.constraints,translated)
    return solver.check()==z.unsat
