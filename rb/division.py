"""Bounded unsigned 128-bit division, emitted directly into sBPF."""
from .language import check


def emit(c, node, env, depth):
    check(len(node.args)==4 and not node.keywords, 'expected four limbs')
    fp = 10
    frame = c.frame
    saved = {}
    for reg in range(4,10):
        saved[reg] = c.reserve(8)
        c.store(fp,saved[reg],reg)
    slots=[]
    for arg in node.args:
        c.value(arg,env,depth+1)
        slots.append(c.reserve(8))
        c.store(fp,slots[-1],2)
    for reg,slot in zip((2,3,5,6),slots):
        c.load(reg,fp,slot)
    # r2 holds the remaining dividend bits, then the low quotient.
    # r4:r3 holds the remainder and r6:r5 the divisor.
    high,loop,done = c.label(),c.label(),c.label()
    c.const(4,0)
    # Full-width divisor and a smaller dividend: quotient zero, remainder dividend.
    narrow=c.label()
    small=c.label()
    c.branch('==',6,0,narrow)
    c.branch('<',3,6,small,reg=True)
    c.branch('>',3,6,high,reg=True)
    c.branch('>=',2,5,high,reg=True)
    c.mark(small)
    if node.func.id=='__rb17quot':c.const(2,0)
    elif node.func.id=='__rb17remhi':c.mov(2,3)
    c.jump(done)
    c.mark(narrow)
    c.check('==',5,0,13)
    if node.func.id=='__rb17remhi':
        c.const(2,0)
        c.jump(done)
    fast=c.label()
    c.branch('==',3,0,fast)
    c.alu('%',3,5,reg=True)
    c.branch('!=',3,0,high)
    c.mark(fast)
    mode=node.func.id
    if mode=='__rb17remhi':c.const(2,0)
    else:c.alu('/' if mode=='__rb17quot' else '%',2,5,reg=True)
    c.jump(done)
    c.mark(high)
    # For a single-word divisor, consume the upper 32 dividend bits
    # together when the shifted remainder still fits in one register.
    slow=c.label()
    c.const(8,64)
    c.branch('!=',6,0,slow)
    c.const(7,1<<32)
    c.branch('>=',3,7,slow,reg=True)
    c.mov(9,2)
    c.alu('/',9,7,reg=True)
    c.alu('*',3,7,reg=True)
    c.alu('+',3,9,reg=True)
    c.alu('*',2,7,reg=True)
    c.mov(9,3)
    c.alu('/',9,5,reg=True)
    c.alu('+',2,9,reg=True)
    c.alu('%',3,5,reg=True)
    c.const(8,32)
    c.branch('>=',3,7,slow,reg=True)
    # The remaining 32 bits now fit too. Pack the two quotient digits.
    c.mov(9,2)
    c.alu('/',9,7,reg=True)
    c.alu('*',3,7,reg=True)
    c.alu('+',3,9,reg=True)
    if mode=='__rb17quot':
        c.alu('*',2,7,reg=True)
        c.alu('/',3,5,reg=True)
        c.alu('+',2,3,reg=True)
    elif mode=='__rb17remlo':
        c.mov(2,3)
        c.alu('%',2,5,reg=True)
    else:c.const(2,0)
    c.jump(done)
    c.mark(slow)
    c.const(7,1<<63)
    c.mark(loop)
    for reg in (4,3,2):
        c.alu('+',reg,reg,reg=True)
        if reg!=2:
            skip=c.label()
            c.branch('<',reg-1,7,skip,reg=True)
            c.alu('+',reg,1)
            c.mark(skip)
    take,skip,borrow=c.label(),c.label(),c.label()
    c.branch('<',4,6,skip,reg=True)
    c.branch('>',4,6,take,reg=True)
    c.branch('<',3,5,skip,reg=True)
    c.mark(take)
    c.alu('-',4,6,reg=True)
    c.branch('>=',3,5,borrow,reg=True)
    c.alu('-',4,1)
    c.mark(borrow)
    c.alu('-',3,5,reg=True)
    c.alu('+',2,1)
    c.mark(skip)
    c.alu('-',8,1)
    c.repeat_bounds[len(c.insns)]=63
    c.branch('!=',8,0,loop)
    if mode!='__rb17quot':c.mov(2,3 if mode=='__rb17remlo' else 4)
    c.mark(done)
    for reg,slot in saved.items():c.load(reg,fp,slot)
    c.frame=frame
