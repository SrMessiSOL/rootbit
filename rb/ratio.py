"""Shared sBPFv3 routines for checked, single-rounding wide ratios."""
from .language import check

B = 1 << 32
SCALE = 10**18
MODES = {'muldiv': 0, 'muldiv_up': 1, 'muldiv_strict': 2}


def call(c, name):
    c.emit(0x85, src=1, text='local '+name)


def checked_words(c):
    return (getattr(c, "typed_ranges", False) and c.typed_integers
            and c.optimize and not c.outlining)


def invoke(c, node, env, depth):
    name=node.func.id
    power=name=='pow_scaled'
    check(not node.keywords and len(node.args)==(2 if power else 3),'wrong ratio argument count')
    direct = False
    if not env and c.typed_ranges and not power:
        from .checked_wide import inline_ratio, scalar_arguments, split_ratio
        expr = inline_ratio(c, node)
        if expr is not None:
            c.value(expr, env, depth+1)
            return
        direct = (checked_words(c) and depth == 0 and scalar_arguments(c, node))
        if direct and c.body_index in c.scaled_sites:
            from .scaled_products import emit
            emit(c, node, c.scaled_sites[c.body_index])
            return
        if direct and split_ratio(c, node):
            return
    from .scale40 import constant_ratio
    if getattr(c,"ratio40",False) and constant_ratio(c,node,env,depth):return
    if c.specialize and not env and name=="muldiv_strict" and c.bounded_ratios:
        from .bounded import lower
        if lower(c,node.args,depth):
            c.lowered_ratio = True
            return
    if c.fixed and c.specialize and not env and name=='muldiv':
        import ast
        x,y,den=node.args
        # For x=q*d+r and y<=d both products and the sum fit u64.
        # Keep y live in a pinned input register and use two scratch registers.
        if (isinstance(den,ast.Constant) and type(den.value) is int and
                0<den.value<1<<31 and isinstance(y,ast.Name) and y.id in c.p.inputs
                and y.id in c.pinned and c.pinned[y.id] not in (2,3)
                and c.facts.get(y.id,(0,1<<64))[1]<=den.value):
            c.value(x,env,depth+1)
            reg=c.pinned[y.id]
            c.mov(3,2)
            c.alu('/',2,den.value)
            c.alu('%',3,den.value)
            c.alu('*',2,reg,reg=True)
            c.alu('*',3,reg,reg=True)
            c.alu('/',3,den.value)
            c.alu('+',2,3,reg=True)
            return
    c.ratios.add(name)
    frame=c.frame
    # At a direct checked let, the native word ABI has no live scratch
    # registers. Account pointers are on the frame or in saved r6-r9,
    # locals on the frame, and r0 carries the instruction data pointer.
    # In this profile the prologue already saved that pointer in a
    # dedicated slot before any local was allocated.
    saved = {}
    if direct:
        if c.reg_input:
            saved[0] = c.in_data
    else:
        for reg in (0,1,4,5):
            saved[reg]=c.reserve(8)
            c.store(10,saved[reg],reg)
    if direct:
        from .checked_wide import stage_word
        for i, arg in enumerate(node.args, 2):
            stage_word(c, arg, i)
    else:
        args=[]
        for arg in node.args:
            c.value(arg,env,depth+1)
            slot=c.reserve(8)
            c.store(10,slot,2)
            args.append(slot)
        for i,slot in enumerate(args,2):
            c.load(i,10,slot)
    if not power:c.const(5,MODES[name])
    call(c,'power' if power else 'ratio')
    c.check('!=',5,0,11)
    c.mov(2,0)
    for reg,slot in saved.items():c.load(reg,10,slot)
    c.frame=frame


def power(c):
    # r6 factor, r7 current power, r8 remaining exponent, r9 scale
    c.const(9,SCALE)
    c.mov(6,9)
    c.mov(7,2)
    c.mov(8,3)
    c.branch('>',7,9,'bad_ratio',reg=True)
    c.branch('>',8,65535,'bad_ratio')
    finish,loop,square=c.label(),c.label(),c.label()
    c.branch('==',8,0,finish)
    c.mark(loop)
    c.mov(2,8)
    c.alu('&',2,1)
    c.branch('==',2,0,square)
    if getattr(c,'tuned',False):
        multiply=c.label()
        c.branch('!=',6,9,multiply,reg=True)
        c.mov(6,7)
        c.jump(square)
        c.mark(multiply)
    direct = getattr(c,'inline_power',False) and getattr(c,'precision',False) and getattr(c,'range_opt',False)
    if direct:
        from .precision import scaled
        c.mov(3,7)
        scaled(c, inline=True)
    else:
        c.mov(2,6)
        c.mov(3,7)
        if getattr(c,'precision',False):
            call(c,'scaled')
        else:
            c.mov(4,9)
            c.const(5,0)
            call(c,'ratio')
            c.branch('!=',5,0,'bad_ratio')
        c.mov(6,0)
    c.mark(square)
    c.alu('/',8,2)
    c.branch('==',8,0,finish)
    inline = getattr(c,'range_opt',False) and getattr(c,'precision',False)
    if inline:
        # x = h*B + l, x <= B². Reuse h*l for both cross terms.
        B=10**9
        c.mov(2,7)
        c.alu('%',2,B)
        c.alu('/',7,B)
        c.mov(0,2)
        c.alu('*',0,2,reg=True)
        c.alu('/',0,B)
        c.alu('*',2,7,reg=True)
        c.alu('+',0,2,reg=True)
        c.alu('+',0,2,reg=True)
        c.alu('/',0,B)
        c.alu('*',7,7,reg=True)
        # Both terms are nonnegative and their sum is bounded by SCALE.
        # On the short zero exit the cross term in r0 must also be zero.
        if direct:c.alu('+',7,0,reg=True)
        else:c.alu('+',0,7,reg=True)
    else:
        c.mov(2,7)
        c.mov(3,7)
        if getattr(c,'precision',False):
            call(c,'scaled')
        else:
            c.mov(4,9)
            c.const(5,0)
            call(c,'ratio')
            c.branch('!=',5,0,'bad_ratio')
    if not direct:c.mov(7,0)
    c.repeat_bounds[len(c.insns)]=15
    if c.short_power:
        # A positive exponent remains. A zero square is final.
        # Clear status only on exit when the square is inlined.
        c.branch('!=',7,0,loop)
        if inline:c.const(5,0)
        c.emit(0x95,text='exit')
    else:
        c.branch('!=',8,0,loop)
    c.mark(finish)
    c.mov(0,6)
    c.const(5,0)
    c.emit(0x95,text='exit')


def _split_digits(c):
    """Use the checked-word ABI only when both experiments are enabled."""
    return checked_words(c) and c.compact_ratios and c.bounded_ratios


def ratio(c):
    # r2:r0 = a*b using four base-2^32 partial products.
    def op(symbol,dst,src):c.alu(symbol,dst,src,reg=True)
    # The unsigned high >= denominator check rejects zero before the
    # first variable division, even when rounding wrapped the low limb.
    checked = checked_words(c)
    fused = checked or getattr(c,'fused',False)
    reuse = checked or fused and getattr(c,'range_opt',False)
    # Preserve the short zero exit on checked calls. Deferring rejection
    # until the high-word test would charge for the entire product.
    if checked or not reuse:c.branch('==',4,0,'bad_ratio')
    c.const(9,B)
    if fused:
        c.mov(0,2)
        op('*',0,3)
    def low_word(dst, src):
        # A register MOV32 zero-extends the low digit. This leaf is linked
        # after allocation, so the caller's liveness model stays unchanged.
        if reuse and c.compact_ratios:
            c.emit(0xbc, dst, src, text=f'mov32 r{dst}, r{src}')
        else:
            c.mov(dst,src)
            op('%',dst,9)
    for low,high in ((6,2),(7,3)):
        low_word(low,high)
        op('/',high,9)
    if fused:
        # The low word already wrapped correctly. Accumulate the two
        # cross products with one explicit carry into the upper limb.
        c.mov(8,6)
        op('*',8,7)
        op('/',8,9)
        op('*',7,2)
        op('+',7,8)
        op('*',6,3)
        op('*',2,3)
        op('+',6,7)
        exact=c.label()
        c.branch('>=',6,7,exact,reg=True)
        op('+',2,9)
        c.mark(exact)
        op('/',6,9)
        op('+',2,6)
    else:
        c.mov(0,6)
        op('*',0,7)
        c.mov(8,0)
        op('/',8,9)
        op('%',0,9)
        op('*',7,2)
        op('+',7,8)
        op('*',6,3)
        c.mov(8,7)
        op('%',8,9)
        op('+',6,8)
        op('*',2,3)
        op('/',7,9)
        op('+',2,7)
        c.mov(8,6)
        op('/',8,9)
        op('+',2,8)
        op('*',6,9)
        op('+',0,6)
    # Adjust before division. (2^64-1)^2 + d-1 fits 128 bits.
    adjusted,up,dec=c.label(),c.label(),c.label()
    floor_only = checked and c.wide_ratio and c.ratios == {"muldiv"}
    if not floor_only:
        c.branch('==',5,0,adjusted)
    if not floor_only and (checked or reuse and getattr(c,'dense',False)):
        # ceil(P/d) = floor((P+d-1)/d). Add d with carry before
        # sharing strict's checked decrement. P+d fits two limbs.
        decrement=c.label()
        c.branch('!=',5,1,decrement)
        op('+',0,4)
        c.branch('>=',0,4,decrement,reg=True)
        c.alu('+',2,1)
        c.mark(decrement)
        c.branch('!=',0,0,dec)
        c.branch('==',2,0,'bad_ratio')
        c.alu('-',2,1)
        c.mark(dec)
        c.alu('-',0,1)
    elif not floor_only:
        c.branch('==',5,1,up)
        c.branch('!=',0,0,dec)
        c.branch('==',2,0,'bad_ratio')
        c.alu('-',2,1)
        c.mark(dec)
        c.alu('-',0,1)
        c.jump(adjusted)
        c.mark(up)
        c.mov(3,4)
        c.alu('-',3,1)
        op('+',0,3)
        c.branch('>=',0,3,adjusted,reg=True)
        c.alu('+',2,1)
    c.mark(adjusted)
    c.branch('>=',2,4,'bad_ratio',reg=True)
    wide,normalize,done=c.label(),c.label(),c.label()
    c.branch('!=',2,0,wide)
    op('/',0,4)
    # Keep the same failure edges, including overflow. On the one-word
    # path a second success exit costs one slot and removes one taken jump.
    split = _split_digits(c)
    if split:
        c.const(5,0)
        c.emit(0x95,text='exit')
    else:
        c.jump(done)
    c.mark(wide)
    c.branch('>=',4,9,normalize,reg=True)
    # Small divisor. Each digit can be divided in one 64-bit register.
    # After adjustment r5 is dead until the result status is written.
    # Keep the low digit there and split the upper digit in place.
    high, low = (0,5) if split else (3,0)
    if split:low_word(low,0)
    else:c.mov(high,0)
    op('/',high,9)
    op('*',2,9)
    op('+',2,high)
    c.mov(high,2)
    op('/',high,4)
    op('%',2,4)
    op('*',2,9)
    if not split:op('%',low,9)
    op('+',low,2)
    op('/',low,4)
    op('*',high,9)
    op('+',0,low if split else high)
    c.jump(done)
    c.mark(normalize)
    # Normalize d into [2^63,2^64). Since high<d, shifting the numerator
    # by the same amount cannot overflow 128 bits.
    ready=c.label()
    if fused:
        # d >= B. q=floor(MAX/d) fits one limb and q*d has bit 63 set.
        # Scale both numerator limbs, carrying the high half of low*q.
        c.const(6,-1)
        op('/',6,4)
        c.branch('==',6,1,ready)
        op('*',4,6)
        op('*',2,6)
        c.mov(3,0)
        op('/',3,9)
        op('*',3,6)
        low_word(7,0)
        op('*',7,6)
        op('/',7,9)
        op('+',3,7)
        op('/',3,9)
        op('+',2,3)
        op('*',0,6)
    else:
        c.const(6,1)
        if getattr(c,'compact_wide',False):
            c.const(3,1<<63)
            c.branch('>=',4,3,ready,reg=True)
        for shift in (16,8,4,2,1):
            skip=c.label()
            c.const(3,1<<(64-shift))
            c.branch('>=',4,3,skip,reg=True)
            c.alu('*',4,1<<shift)
            c.alu('*',6,1<<shift)
            c.mark(skip)
        c.branch('==',6,1,ready)
        c.const(3,-1)
        op('/',3,6)
        c.alu('+',3,1)
        c.mov(7,0)
        op('/',7,3)
        op('*',2,6)
        op('+',2,7)
        op('*',0,6)
    c.mark(ready)
    if getattr(c,"ratio40",False) and c.modern and c.specialize:
        from .scale40 import corrected_digits
        return corrected_digits(c,done)
    c.mov(3,4)
    op('/',3,9)
    op('%',4,9)
    step=9 if fused else 1
    if not fused:
        if getattr(c,'compact_wide',False):c.store(10,-8,1)
        c.mov(1,3)
        op('*',1,9)
    # In the normalized path r0 holds the upper digit until it is
    # consumed. The second estimate can then occupy r0 directly.
    high, low = (0,5) if split else (6,0)
    if split:low_word(low,0)
    else:c.mov(high,0)
    op('/',high,9)
    if not split:op('%',low,9)
    if fused:op('*',9,3)
    def limb(r):
        if fused:c.emit(103,r,imm=32,text=f'r{r} <<= 32')
        else:op('*',r,9)
    # Knuth D. r2 is the current remainder; r3:r4 is the divisor.
    # Once the estimate is available, the old numerator can hold the
    # remainder. The final correction only needs to update the quotient.
    rem = 2 if reuse else 7
    for digit in (high,low):
        q = 7 if reuse and digit==high else (0 if split else 5)
        c.mov(q,2)
        op('/',q,3)
        if not reuse:c.mov(7,2)
        op('%',rem,3)
        limb(rem)
        op('+',rem,digit)
        c.mov(8,q)
        op('*',8,4)
        exact=c.label()
        for correction in range(2):
            c.branch('>=',rem,8,exact,reg=True)
            c.alu('-',q,1)
            if reuse and digit==low and correction==1:break
            op('-',8,4)
            op('+',rem,step)
            if not correction:c.branch('<',rem,step,exact,reg=True)
        c.mark(exact)
        if digit==high:
            if not reuse:c.mov(2,7)
            op('-',2,8)
            if not reuse:c.mov(6,5)
            limb(7 if reuse else 6)
    if split:op('+',0,7)
    else:
        c.mov(0,7 if reuse else 6)
        op('+',0,5)
    if not fused and getattr(c,'compact_wide',False):c.load(1,10,-8)
    c.mark(done)
    c.const(5,0)
    c.emit(0x95,text='exit')


def append(c):
    if 'pow_scaled' in c.ratios:
        if getattr(c,'precision',False) and not (getattr(c,'inline_power',False) and getattr(c,'range_opt',False)):
            from .precision import scaled
            scaled(c)
        c.mark('power')
        power(c)
    c.mark('ratio')
    ratio(c)
    c.mark('bad_ratio')
    c.const(5,1)
    c.emit(0x95,text='exit')
    for i,(op,d,s,off,imm,text) in enumerate(c.insns):
        # Native leaf and wide call offsets are resolved later by leaf.append.
        if op==0x85 and s==1 and not text.startswith("local __rbi_"):
            c.insns[i]=(op,d,s,off,c.labels[text.split()[1]]-i-1,text)
