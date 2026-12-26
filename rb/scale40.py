"""Shared ratio facts. No finance selectors or project layout dependencies."""
import ast

MAX = (1 << 64) - 1
SHORT = 1 << 22
MID = 1 << 16


def reciprocal(c, denominator, scratch, long_label):
    """Caller has already rejected d=0. Keep MAX//d on the long edge."""
    c.const(scratch,-1)
    c.alu('/',scratch,denominator,reg=True)
    c.branch('<',scratch,SHORT,long_label)


def constant_ratio(c, node, env, depth):
    """Fold bounded literal ratios without dropping evaluation of x."""
    if not c.modern or not c.specialize or env or node.func.id not in ('muldiv','muldiv_up'):
        return False
    x,y,d = node.args
    def literal(n):
        return isinstance(n,ast.Constant) and type(n.value) is int and 0<=n.value<=MAX
    if not literal(d) or d.value==0:
        return False
    if literal(x) and not literal(y):
        x,y=y,x
    if not literal(y) or y.value>d.value:
        return False
    if y.value!=d.value and d.value>=1<<31:
        return False
    c.value(x,env,depth+1)
    if y.value==d.value:
        return True
    c.mov(3,2)
    c.alu('/',2,d.value)
    c.alu('%',3,d.value)
    c.alu('*',2,y.value)
    c.alu('*',3,y.value)
    if node.func.id=='muldiv_up':
        c.alu('+',3,d.value-1)
    c.alu('/',3,d.value)
    c.alu('+',2,3,reg=True)
    return True


def corrected_digits(c, done=None):
    """Divide normalized r2:r0 by r4. Entry has r9 = B and r2 < r4."""
    c.mov(3,4)
    c.alu('/',3,9,reg=True)
    c.mov(6,0)
    c.alu('/',6,9,reg=True)
    c.alu('%',0,9,reg=True)
    c.mov(9,4)
    c.emit(0xbc,4,4,text='mov32 r4, r4')
    for first in (True,False):
        dst=7 if first else 5
        c.mov(dst,2)
        c.alu('/',dst,3,reg=True)
        c.alu('%',2,3,reg=True)
        c.emit(0x67,2,imm=32,text='r2 <<= 32')
        c.alu('+',2,6 if first else 0,reg=True)
        if first:
            c.mov(8,7)
            c.alu('*',8,4,reg=True)
            c.branch('>=',2,8,'plainRem40',reg=True)
            c.alu('-',2,8,reg=True)
            c.alu('-',7,1)
            c.alu('+',2,9,reg=True)
            c.branch('<',2,9,'highDone40',reg=True)
            c.alu('-',7,1)
            c.alu('+',2,9,reg=True)
            c.jump('highDone40')
            c.mark('plainRem40')
            c.alu('-',2,8,reg=True)
            c.mark('highDone40')
            c.emit(0x67,7,imm=32,text='r7 <<= 32')
        else:
            # Only the digit is live. Compare the exact deficit to D.
            c.mov(0,5)
            c.alu('*',5,4,reg=True)
            c.branch('>=',2,5,'lowDone40',reg=True)
            c.alu('-',0,1)
            c.alu('-',5,2,reg=True)
            c.branch('<=',5,9,'lowDone40',reg=True)
            c.alu('-',0,1)
            c.mark('lowDone40')
            c.alu('+',0,7,reg=True)
            if done is not None:
                c.mark(done)
            c.const(5,0)
    c.emit(0x95,text='exit')
