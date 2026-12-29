"""Bounded unsigned 128-bit division, emitted directly into sBPF.

When a checked magnitude fits one word and its divisor is a proven
positive word, quotient and remainder must agree with single-word
division and the remainder's high limb is zero. A proven wider divisor
gives quotient zero and leaves that magnitude unchanged. Retain the
general path for unknown bounds or potentially failing operands. A known
zero upper divisor limb alone may prune the full-divisor branches, with
all operands still evaluated and the zero check still in place.
Signed conversion, MIN / -1, zero checks and error order remain the
responsibility of the surrounding checked lowering.
"""
import ast
from . import opt
from .language import check


def single_word(c, node, env, depth):
    """Specialize only materialized caller operands on this execution path."""
    if env or c.intervals is None:
        return False
    # A skipped operand must be a valid literal or an immutable word,
    # including the discarded low limb when returning a zero remainder high.
    if not all(isinstance(arg, (ast.Name, ast.Constant)) for arg in node.args):
        return False
    limits = [opt.bounds(arg, c.intervals.ranges) for arg in node.args]
    if None in limits or limits[1] != (0, 0):
        return False
    low, _, divisor, _ = node.args
    mode = node.func.id
    if limits[3][0] > 0:
        if mode == "__rb17remlo":
            c.value(low, env, depth + 1)
        else:
            c.const(2, 0)
    elif limits[3] == (0, 0) and limits[2][0] > 0:
        if mode == "__rb17remhi":
            c.const(2, 0)
        else:
            operation = ast.Div() if mode == "__rb17quot" else ast.Mod()
            c.value(ast.BinOp(low, operation, divisor), env, depth + 1)
    else:
        return False
    return True


def compact(c, node, env, depth):
    """Specialize an unsigned magnitude only after both limbs are materialized."""
    low, high, d, upper = node.args
    if not all(isinstance(a, ast.Constant) and type(a.value) is int
               and 0 <= a.value < 1 << 64 for a in (d, upper)):
        return False
    for a in (low, high):
        if isinstance(a, ast.Constant) and type(a.value) is int and 0 <= a.value < 1 << 64:
            continue
        if not (isinstance(a, ast.Name) and (a.id in c.locals or a.id in (env or {}))):
            return False  # a discarded operand might itself fail
    mode = node.func.id
    divisor = d.value + (upper.value << 64)
    if divisor == 1 << 64:
        if mode == "__rb17remhi":
            c.const(2, 0)
        else:
            c.value(high if mode == "__rb17quot" else low, env, depth + 1)
        return True
    if not 1 <= divisor <= 1 << 48:
        return False
    if mode == "__rb17remhi":
        c.const(2, 0)
        return True

    # Start from high % d. For a base B with d*B <= 2^64,
    # r*B + digit <= d*B-1, so a single register holds each step.
    # Consume the next high digit of r2 and append the new quotient
    # digit in the vacated low bits. Only the low quotient is requested.
    bits = 32 if divisor <= 1 << 32 else 16
    frame = c.frame
    saved = {}
    for reg in (4, 5, 6, 7):
        saved[reg] = c.reserve(8)
        c.store(10, saved[reg], reg)
    c.value(high, env, depth + 1)
    c.const(6, divisor)
    c.alu("%", 2, 6, reg=True)
    c.mov(3, 2)
    c.value(low, env, depth + 1)
    c.const(4, 1 << bits)
    if bits != 32:
        c.const(7, 1 << (64 - bits))
    for _ in range(64 // bits):
        c.mov(5, 2)
        c.alu("/", 5, 4 if bits == 32 else 7, reg=True)
        c.alu("*", 2, 4, reg=True)
        c.alu("*", 3, 4, reg=True)
        c.alu("+", 3, 5, reg=True)
        if mode == "__rb17quot":
            c.mov(5, 3)
            c.alu("/", 5, 6, reg=True)
            c.alu("+", 2, 5, reg=True)
        c.alu("%", 3, 6, reg=True)
    if mode == "__rb17remlo":
        c.mov(2, 3)
    for reg, slot in saved.items():
        c.load(reg, 10, slot)
    c.frame = frame
    return True


def direct(c, node, env, depth):
    """A checked top-level binding has no live scratch registers."""
    if (env or depth or not c.typed_integers or c.intervals is None
            or c.fixed or c.pinned or c.native_env is not None or not hasattr(c, "body_index")):
        return False
    row = c.p.body[c.body_index][1]
    if row[0] != "let" or row[-1] is not node:
        return False
    for i, arg in enumerate(node.args):
        if isinstance(arg, ast.Constant) and type(arg.value) is int and 0 <= arg.value <= opt.MAX:
            continue
        if isinstance(arg, ast.Name):
            if arg.id in c.locals or (c.reg_input and arg.id in c.p.inputs):
                continue
        if isinstance(arg, ast.Attribute) and isinstance(arg.value, ast.Name):
            # The final load cannot use r5 as scratch after loading D.low.
            if i < 3 or c.account(arg.value.id).reg is not None:
                continue
        return False
    return True


def stage(c, arg, reg, *, keep_input=False):
    """Retain source validation and any account pointer reload."""
    pc = len(c.insns)
    c.value(arg, depth=1)
    if reg == 2:
        return
    if c.insns[pc][:3] == (0x79, 5, 10):
        pc += 1
    op, dst, src, off, imm, text = c.insns[pc]
    check(dst == 2 and ((op in (0x71, 0x69, 0x61, 0x79, 0xb7) and len(c.insns) == pc+1)
                        or (op == 0x18 and len(c.insns) == pc+2 and c.insns[pc+1][0] == 0)),
          "unexpected division argument load")
    original = c.insns[pc]
    c.insns[pc] = op, reg, src, off, imm, text.replace(" r2,", f" r{reg},")
    # Only the destination changed. A marked read still has the same
    # source register, offset and width, even across a preceding loop.
    if keep_input and c.input_loads.get(id(original)) is original:
        replacement = c.insns[pc]
        c.input_loads[id(replacement)] = replacement


def shift(c, reg, bits):
    c.emit(0x67 if bits > 0 else 0x77, reg, imm=abs(bits),
           text=f"r{reg} {'<<' if bits > 0 else '>>'}= {abs(bits)}")


def digit_shift(c, reg, bits):
    """Use positive immediate operands with known register effects."""
    distance = abs(bits)
    while distance:
        step = min(distance, 30)
        c.alu("*" if bits > 0 else "/", reg, 1 << step)
        distance -= step


def bounded_digits(c, quotient, bits, done):
    """Finish r3:r2 / r5 with at most two full digits or 64/bits narrow ones."""
    # Keep the cheap two-digit path for a small running remainder, even
    # when the declared divisor bound is large. A full digit that would
    # overflow switches to narrower digits before consuming any input.
    narrow = c.label()
    c.const(1, 2)
    for width in (32, bits):
        if width != 32:
            c.mark(narrow)
            c.alu("*", 1, 32 // width)
        again = c.label()
        c.mark(again)
        if width == 32:
            c.const(4, 1 << 32)
            c.branch(">=", 3, 4, narrow, reg=True)
        c.mov(4, 2)
        digit_shift(c, 4, width - 64)
        digit_shift(c, 2, width)
        digit_shift(c, 3, width)
        c.alu("+", 3, 4, reg=True)
        if quotient:
            c.mov(4, 3)
            c.alu("/", 4, 5, reg=True)
            c.alu("+", 2, 4, reg=True)
        c.alu("%", 3, 5, reg=True)
        c.alu("-", 1, 1)
        c.repeat_bounds[len(c.insns)] = 64 // width - 1
        c.branch("!=", 1, 0, again)
        if not quotient:
            c.mov(2, 3)
        if width == 32:
            c.jump(done)


def bounded_division(c, node, env, depth):
    """Direct compact u128 / u64 with a checked bound on the divisor."""
    if (not c.compact_math or c.field_facts is None or c.intervals is None
            or node.func.id == "__rb17remhi"):
        return False
    # Only the literal zero upper divisor limb may be omitted. Stage
    # every other operand once, in order, with the normal load checks.
    divisor, upper = node.args[2:]
    if (not isinstance(upper, ast.Constant) or type(upper.value) is not int or upper.value != 0
            or not direct(c, node, env, depth)):
        return False
    limits = c.field_facts.bounds(divisor, c.intervals.ranges)
    if limits is None or not 0 <= limits[0] <= limits[1] <= 1 << 62:
        return False
    # Preserve quotient reuse on already-specialized immutable sites.
    if isinstance(divisor, ast.Name) and c.word_proofs:
        known = opt.bounds(divisor, c.intervals.ranges)
        if known is not None and known[1] <= 1 << 32:
            return False
    # The loop backedge invalidates register-based input provenance.
    # Preserve the emitter's independent read classification at these sites.
    loop = limits[1] > 1 << 48
    for arg, reg in zip(node.args[:3], (2, 3, 5), strict=True):
        stage(c, arg, reg, keep_input=loop)
    if limits[0] == 0:
        c.check("==", 5, 0, 13)
    quotient = node.func.id == "__rb17quot"
    wide, done = c.label(), c.label()
    c.alu("%", 3, 5, reg=True)
    c.branch("!=", 3, 0, wide)
    c.alu("/" if quotient else "%", 2, 5, reg=True)
    c.jump(done)
    c.mark(wide)
    if loop:
        bits = 8 if limits[1] <= 1 << 56 else 4 if limits[1] <= 1 << 60 else 2
        bounded_digits(c, quotient, bits, done)
        c.mark(done)
        return True
    # R < D. Choose k so that R*2**k + digit <= D*2**k - 1 < 2**64.
    # Each quotient digit fits k bits and replaces consumed input bits.
    # r1 extracts the next digit. The wrapping shift of r2 is intentional.
    widths = ((32, 32) if limits[1] <= 1 << 32 else
              (22, 21, 21) if limits[1] <= 1 << 42 else (16, 16, 16, 16))
    for i, bits in enumerate(widths):
        last = i + 1 == len(widths)
        if i == 0 or bits != widths[i-1]:
            c.const(1, 1 << (64-bits))
        base = 1 if bits == 32 else 1 << bits
        c.mov(4, 2)
        c.alu("/", 4, 1, reg=True)
        if quotient or not last:
            c.alu("*", 2, base, reg=bits == 32)
        c.alu("*", 3, base, reg=bits == 32)
        c.alu("+", 3, 4, reg=True)
        if quotient:
            c.mov(4, 3)
            c.alu("/", 4, 5, reg=True)
            c.alu("+", 2, 4, reg=True)
        if not quotient or not last:
            c.alu("%", 3, 5, reg=True)
    if not quotient:
        c.mov(2, 3)
    c.mark(done)
    return True


def word_digits(c, mode, small, done, *, nonzero=False):
    """Divide r3:r2 by r5. Only the low quotient or remainder is requested."""
    quotient = mode == "__rb17quot"
    wide = c.label()
    if not nonzero:
        c.check("==", 5, 0, 13)
    if mode == "__rb17remhi":
        c.const(2, 0)
        return
    c.alu("%", 3, 5, reg=True)
    c.branch("!=", 3, 0, wide)
    c.alu("/" if quotient else "%", 2, 5, reg=True)
    c.jump(done)
    c.mark(wide)
    # R < D. Each next digit is floor((R*B+v) / D), B=2^32.
    # With a proven small divisor both digits take the scalar path.
    repeat, normalize, exact, next_digit = [c.label() for _ in range(4)]
    if not small:
        c.const(1, 2)
        c.mark(repeat)
    for i in range(2 if small else 1):
        c.mov(4, 2)
        shift(c, 4, -32)
        if quotient or not i:
            shift(c, 2, 32)
        if not small:
            c.mov(6, 3)
            shift(c, 6, -32)
            c.branch("!=", 6, 0, normalize)
        shift(c, 3, 32)
        c.alu("+", 3, 4, reg=True)
        if quotient:
            c.mov(4, 3)
            c.alu("/", 4, 5, reg=True)
            c.alu("+", 2, 4, reg=True)
        if not quotient or not i:
            c.alu("%", 3, 5, reg=True)
    if not small:
        c.jump(next_digit)
        c.mark(normalize)
        # R >= B implies D > B. A=floor(MAX/D) < B and A*D has its
        # high bit set. Scale just this 96-bit partial dividend. Neither
        # R*A + floor(v*A/B) nor v*A can overflow a word.
        c.const(6, -1)
        c.alu("/", 6, 5, reg=True)
        c.mov(7, 5)
        c.alu("*", 7, 6, reg=True)
        c.alu("*", 3, 6, reg=True)
        c.alu("*", 4, 6, reg=True)
        c.mov(8, 4)
        shift(c, 8, -32)
        c.alu("+", 3, 8, reg=True)
        shift(c, 4, 32)
        shift(c, 4, -32)
        # Let A*D = H*B+L. Estimate q from H and subtract q*L.
        # The estimate is at most B+1 and needs at most two corrections.
        c.mov(8, 7)
        shift(c, 8, -32)
        c.mov(9, 3)
        c.alu("/", 9, 8, reg=True)
        c.alu("%", 3, 8, reg=True)
        shift(c, 3, 32)
        c.alu("+", 3, 4, reg=True)
        c.mov(4, 7)
        shift(c, 4, 32)
        shift(c, 4, -32)
        c.alu("*", 4, 9, reg=True)
        for i in range(2):
            c.branch(">=", 3, 4, exact, reg=True)
            if quotient:
                c.alu("-", 9, 1)
            c.alu("+", 3, 7, reg=True)
            if not i:
                c.branch("<", 3, 7, exact, reg=True)
        c.mark(exact)
        c.alu("-", 3, 4, reg=True)
        c.alu("/", 3, 6, reg=True)
        if quotient:
            c.alu("+", 2, 9, reg=True)
        c.mark(next_digit)
        c.alu("-", 1, 1)
        c.repeat_bounds[len(c.insns)] = 1
        c.branch("!=", 1, 0, repeat)
    if not quotient:
        c.mov(2, 3)


def _compact_full(c):
    """Keep the original lowering unless all arithmetic experiments apply."""
    return c.compact_math and c.compact_ratios and c.wide_ratio


def _one(c, mode, upper, done):
    """Entered only for N >= D and a two-word divisor."""
    # H:L >= U:V with floor(H / 2) < U implies N < 2*D.
    longer = c.label()
    c.mov(9, 3)
    shift(c, 9, -1)
    c.branch(">=", 9, upper, longer, reg=True)
    if mode == "__rb17quot":
        c.const(2, 1)
    elif mode == "__rb17remlo":
        c.alu("-", 2, 5, reg=True)
    else:
        exact = c.label()
        c.alu("-", 3, upper, reg=True)
        c.branch(">=", 2, 5, exact, reg=True)
        c.alu("-", 3, 1)
        c.mark(exact)
        c.mov(2, 3)
    c.jump(done)
    c.mark(longer)


def _prefix(c, upper, slow):
    """Drop a byte only if the new prefix is smaller than the divisor."""
    # r4:r3 is the exact prefix followed by r8 unconsumed bits in r2.
    # Test its next high word first. No overflow is possible here since
    # r8 >= 16 at loop entry, so the prefix has at most 112 bits.
    again, undo = c.label(), c.label()
    c.mark(again)
    c.mov(9, 3)
    shift(c, 9, -56)
    shift(c, 4, 8)
    c.alu("+", 4, 9, reg=True)
    c.branch(">=", 4, upper, undo, reg=True)
    shift(c, 3, 8)
    c.mov(9, 2)
    shift(c, 9, -56)
    c.alu("+", 3, 9, reg=True)
    shift(c, 2, 8)
    c.alu("-", 8, 8)
    c.repeat_bounds[len(c.insns)] = 6
    c.branch(">", 8, 8, again)
    c.jump(slow)
    c.mark(undo)
    shift(c, 4, -8)


def _two_digits(c, mode, slow, done):
    """Share the scalar fallback in a dynamic two-word division."""
    # r8 counts unconsumed bits. When the remainder no longer fits
    # 32 bits, resume ordinary restoring division at exactly that bit.
    again = c.label()
    c.const(7, 1 << 32)
    c.mark(again)
    c.branch(">=", 3, 7, slow, reg=True)
    c.mov(9, 2)
    c.alu("/", 9, 7, reg=True)
    c.alu("*", 3, 7, reg=True)
    c.alu("+", 3, 9, reg=True)
    c.alu("*", 2, 7, reg=True)
    if mode == "__rb17quot":
        c.mov(9, 3)
        c.alu("/", 9, 5, reg=True)
        c.alu("+", 2, 9, reg=True)
    c.alu("%", 3, 5, reg=True)
    c.alu("-", 8, 32)
    c.repeat_bounds[len(c.insns)] = 1
    c.branch("!=", 8, 0, again)
    if mode == "__rb17remlo":
        c.mov(2, 3)
    c.jump(done)


def emit(c, node, env, depth):
    check(len(node.args)==4 and not node.keywords, 'expected four limbs')
    if single_word(c, node, env, depth):
        return
    if bounded_division(c, node, env, depth):
        return
    if c.compact_math and c.typed_integers and compact(c, node, env, depth):
        return
    fp = 10
    frame = c.frame
    saved = {}
    word_divisor = (not env and c.intervals is not None
                    and opt.bounds(node.args[3], c.intervals.ranges) == (0, 0))
    # Facts.bind records a native result only after the call succeeds.
    # An upper bound alone permits two digits, never removal of a zero
    # check. Preserve the compact policy for all other dynamic divisors.
    d = node.args[2]
    limits = opt.bounds(d, c.intervals.ranges) if word_divisor and c.word_proofs else None
    bounded = isinstance(d, ast.Name) and limits is not None and limits[1] <= 1 << 32
    full = not word_divisor and _compact_full(c) and direct(c, node, env, depth)
    simple = full or (not c.compact_math or bounded) and direct(c, node, env, depth)
    if simple and not full:
        from .paired_ratios import reuse
        if reuse(c, node):
            return
    small = simple and word_divisor and (bounded or isinstance(d, ast.Constant) and d.value <= 1 << 32)
    # At a top-level checked binding r0 is the input pointer and r1-r5
    # are scratch. Keep the generic save set in nested expressions.
    upper = 1 if simple else 6
    registers = range(4, 10)
    if simple:
        registers = () if small else range(6 if word_divisor else 7, 10)
    for reg in registers:
        saved[reg] = c.reserve(8)
        c.store(fp,saved[reg],reg)
    if simple:
        for arg, reg in zip(node.args, (2, 3, 5) if word_divisor else (2, 3, 5, upper)):
            stage(c, arg, reg, keep_input=full)
        if word_divisor:
            done = c.label()
            word_digits(c, node.func.id, small, done,
                        nonzero=small and limits is not None and limits[0] > 0)
            c.mark(done)
            for reg, slot in saved.items():
                c.load(reg, fp, slot)
            c.frame = frame
            return
    else:
        slots=[]
        for arg in node.args:
            c.value(arg,env,depth+1)
            slots.append(c.reserve(8))
            c.store(fp,slots[-1],2)
        for reg,slot in zip((2,3,5,6),slots):
            c.load(reg,fp,slot)
    # r2 holds the remaining dividend bits, then the low quotient.
    # r4:r3 holds the remainder and upper:r5 the divisor.
    high,loop,done = c.label(),c.label(),c.label()
    c.const(4,0)
    # Full-width divisor and a smaller dividend: quotient zero, remainder dividend.
    if not word_divisor:
        narrow=c.label()
        small=c.label()
        c.branch('==',upper,0,narrow)
        c.branch('<',3,upper,small,reg=True)
        c.branch('>',3,upper,high,reg=True)
        c.branch('>=',2,5,high,reg=True)
        c.mark(small)
        if node.func.id=='__rb17quot':c.const(2,0)
        elif node.func.id=='__rb17remhi':c.mov(2,3)
        c.jump(done)
        c.mark(narrow)
    c.check('==',5,0,13)
    mode=node.func.id
    if mode=="__rb17remhi":
        c.const(2,0)
        c.jump(done)
    upper_only = simple and mode == "__rb17remhi"
    if not upper_only:
        fast=c.label()
        if not simple:c.branch('==',3,0,fast)
        c.alu('%',3,5,reg=True)
        c.branch('!=',3,0,high)
        c.mark(fast)
        if mode=='__rb17remhi':c.const(2,0)
        else:c.alu('/' if mode=='__rb17quot' else '%',2,5,reg=True)
        c.jump(done)
    c.mark(high)
    slow=c.label()
    c.const(8,64)
    if full:
        if not upper_only:
            wide = c.label()
            c.branch("!=", upper, 0, wide)
            _two_digits(c, mode, slow, done)
            c.mark(wide)
        _one(c, mode, upper, done)
        _prefix(c, upper, slow)
    elif simple:
        # If (H >> 8) < D.high then (H:L >> 8) < D. The first 56
        # quotient bits are zero. Start with that exact remainder.
        ordinary = slow if upper_only else c.label()
        c.mov(9, 3)
        shift(c, 9, -8)
        c.branch(">=", 9, upper, ordinary, reg=True)
        c.mov(4, 9)
        shift(c, 3, 56)
        c.mov(9, 2)
        shift(c, 9, -8)
        c.alu("+", 3, 9, reg=True)
        shift(c, 2, 56)
        c.const(8, 8)
        if not upper_only:
            c.jump(slow)
            c.mark(ordinary)
    # A one-word divisor always yields a one-word remainder. Its upper
    # result already returned zero above, so omit the scalar paths.
    if not full and not upper_only:
        if not word_divisor:
            c.branch('!=',upper,0,slow)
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
    c.branch('<',4,upper,skip,reg=True)
    c.branch('>',4,upper,take,reg=True)
    c.branch('<',3,5,skip,reg=True)
    c.mark(take)
    c.alu('-',4,upper,reg=True)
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
