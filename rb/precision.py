"""Exact single-rounding arithmetic for statically bounded call sites."""
from .sbpf import Assembler
from .adaptive import splice
from .tuned import MAX,ANY


def scaled(c, *, inline=False):
    # For x=hB+l and y=kB+m, floor(xy/B²) =
    # hk + floor((hm+kl+floor(lm/B))/B). B=10^9, x,y <= B².
    B=10**9
    # In the loop, consume and update r6 directly. Keep r7 for squaring.
    x = 6 if inline else 2
    if not inline:c.mark('scaled')
    c.mov(4,x)
    c.mov(5,3)
    c.alu('%',4,B)
    c.alu('%',5,B)
    c.alu('/',x,B)
    c.alu('/',3,B)
    c.mov(0,4)
    c.alu('*',0,5,reg=True)
    c.alu('/',0,B)
    c.alu('*',4,3,reg=True)
    c.alu('*',5,x,reg=True)
    c.alu('+',0,4,reg=True)
    c.alu('+',0,5,reg=True)
    c.alu('/',0,B)
    c.alu('*',x,3,reg=True)
    if inline:
        c.alu('+',x,0,reg=True)
        return
    c.alu('+',0,2,reg=True)
    # Only the accumulator calls this leaf when squaring is inlined.
    # It consumes r0 alone and both power exits explicitly clear r5.
    if not getattr(c,'range_opt',False):c.const(5,0)
    c.emit(0x95,text='exit')


def specialize(c,calls):
    for i,state in reversed(calls):
        if c.insns[i][5]!='local ratio':continue
        d,hi=state.get(4,ANY)
        mode,top=state.get(5,ANY)
        if d!=hi or not d or mode!=top or mode not in (0,1):continue
        x,y=2,3
        if state.get(x,ANY)[1]<state.get(y,ANY)[1]:x,y=y,x
        bound=state.get(y,ANY)[1]
        base=d
        if d==10**18 and not mode:base=10**9
        if bound>base or (base-1)*(bound+mode)>MAX:continue
        a=Assembler()
        a.unique=c.unique
        a.mov(0,x)
        reg=base>=1<<31
        arg=4 if reg else base
        a.alu('/',0,arg,reg=reg)
        a.alu('%',x,arg,reg=reg)
        a.alu('*',0,y,reg=True)
        a.alu('*',x,y,reg=True)
        if mode:
            if reg:
                a.alu('-',4,1)
                a.alu('+',x,4,reg=True)
                a.alu('+',4,1)
            else:a.alu('+',x,base-1)
        a.alu('/',x,arg,reg=reg)
        a.alu('+',0,x,reg=True)
        if base!=d:a.alu('/',0,base)
        a.const(5,0)
        splice(c,i,1,a)


def forward_returns(c,live,frozen,erase):
    """Send a call result straight to its destination before frame restores."""
    labels=set(c.labels.values())
    for i,row in enumerate(c.insns):
        if row[:3]!=(191,2,0) or i in frozen or i in erase:continue
        restored=set()
        for j in range(i+1,len(c.insns)):
            if j in labels or j in frozen or j in erase:break
            op,d,s,o,_,_=c.insns[j]
            if op==121 and s==10 and d!=2:
                restored.add(d)
                continue
            if 2 in live[j+1] or s!=2:break
            a=Assembler()
            if op==191 and d not in restored:
                a.mov(d,0)
            elif op==123 and d==10 and all(c.insns[h][3]!=o for h in range(i+1,j)):
                a.store(10,o,0)
            else:break
            if a.insns:c.insns[i]=a.insns[0]
            else:erase.add(i)
            erase.add(j)
            break
