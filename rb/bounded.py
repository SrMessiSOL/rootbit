"""Bound-driven lowering for strict proportional prices with literal parameters."""
import ast
from functools import lru_cache
from .language import check

M=1<<64


@lru_cache(maxsize=128)
def certificate(lo,hi,scale,offset):
    # One high and one low digit. The divisor times radix must fit u64.
    if not (0<lo<=hi<M and 0<scale<M and 0<offset<M-hi):
        return None
    shift=min(30,64-(hi+offset-1).bit_length())
    if shift<1:return None
    radix=1<<shift
    high,low=divmod(scale*offset,radix)
    if high>=M:return None
    try:
        import z3 as z
    except ImportError as exc:
        raise ValueError('bounded-ratios requires z3-solver') from exc
    x,h,l,q,r=z.Ints('principal high_digit carry low_digit remainder')
    d=x+offset
    value=scale-1-h*radix-q
    solver=z.Solver()
    solver.set(timeout=5000)
    # Avoid asking the nonlinear solver to discover the cancellation.
    # First certify the monotonicity used by the quotient bound.
    quotient=z.Int("arbitrary_quotient")
    solver.add(d>0,quotient>=scale,quotient*d<scale*d)
    check(solver.check()==z.unsat,'unproved quotient monotonicity')
    # Represent the two products by independent integers. This relaxes the
    # constraints, so unsatisfiability still proves the original conditions.
    hd,qd=z.Ints('price_high_product price_low_product')
    product=hd*radix+qd
    identity=x*scale-1-(value*d+(d-1-r))
    relaxed=x*scale-1-(scale*d-product-1-r)
    check(z.is_true(z.simplify(identity==z.substitute(relaxed,(hd,h*d),(qd,q*d)),
                               som=True)), 'price identity mismatch')
    solver.reset()
    solver.set(timeout=5000)
    solver.add(x>=lo,x<=hi,l>=0,l<d,r>=0,r<d,
               high==hd+l,l*radix+low==qd+r)
    solver.add(z.Or(l*radix+low>=M,product>=scale*d,
                    relaxed!=0,d-1-r<0,d-1-r>=d))
    check(solver.check()==z.unsat,'unproved bounded price')
    return radix,high,low


def lower(c,args,depth):
    """The denominator is either a pure sum or its unchanged scalar copy."""
    from .path_bounds import offset
    x,y,den=args
    if not (c.path is not None and (not c.typed_integers or c.intervals is not None)
            and isinstance(x,ast.Name) and
            isinstance(y,ast.Constant) and type(y.value) is int):
        return False
    link = c.path.offsets.get(den.id) if isinstance(den,ast.Name) else offset(den)
    if not link or link[0] != x.id:
        return False
    limits=c.path.words.get(x.id)
    if not limits:return False
    digits=certificate(*limits,y.value,link[1])
    if not digits:return False
    radix,high,low=digits
    # The proof makes the sum total. Its prior evaluation is never moved.
    c.value(den,None,depth+1)
    frame=c.frame
    slot=c.reserve(8)
    c.store(10,slot,4)
    c.const(3,high)
    c.mov(4,3)
    c.alu('/',3,2,reg=True)
    c.alu('%',4,2,reg=True)
    c.alu('*',3,radix)
    c.alu('*',4,radix)
    c.alu('+',4,low)
    c.alu('/',4,2,reg=True)
    c.const(2,y.value-1)
    c.alu('-',2,3,reg=True)
    c.alu('-',2,4,reg=True)
    c.load(4,10,slot)
    c.frame=frame
    return True
