"""Use exact operands in the final allocated program, before linking.

Walk only the fallthrough of a single-entry region. Replacing a read
does not kill its producer. Whole-CFG liveness makes that decision later.
"""
from .frame_registers import LD, MOV, ST, TEMPS, _live, _move, _regions, _retire_frame_values
from .known_bits import LOW, NAMES, PURE, _immediate, _retire
from .registers import ARITH, BRANCH, READ
from .sbpf import ALU, FP, JUMPS
from .schedule import compact

TEST = {v: k for k, v in JUMPS.items()}
REVERSE = {"==": "==", "!=": "!=", "<": ">", ">": "<", "<=": ">=", ">=": "<="}


def _small(value):
    return type(value) is int and 0 <= value < 1 << 31


def _compare(row, regs, source):
    op, d, s, target, imm, _ = row
    cond = TEST[op & ~8]
    lhs = source(d)
    rhs = source(s) if op & 8 else 0
    if op & 8:
        if _small(regs.get(s)):
            imm, rhs, op = regs[s], 0, op - 8
        elif _small(regs.get(d)):
            # Compare y > x when x < y and only x is a small literal.
            cond = REVERSE[cond]
            lhs, rhs, op, imm = rhs, 0, JUMPS[cond], regs[d]
    operand = f"r{rhs}" if op & 8 else str(imm)
    return op, lhs, rhs, target, imm, f"if r{lhs} {cond} {operand} goto {target}"


def _alu(row, value, replacement):
    op, d, _, _, _, _ = row
    base = op - 8
    if base == ALU["&"] and value == LOW:
        return 0xbc, d, d, 0, 0, f"mov32 r{d}, r{d}"
    if type(value) is int and value > 1 and not value & (value - 1):
        bits = value.bit_length() - 1
        if base in (ALU["*"], ALU["/"]):
            left = base == ALU["*"]
            return 0x67 if left else 0x77, d, 0, 0, bits, f"r{d} {'<<' if left else '>>'}= {bits}"
        if base == ALU["%"]:
            if bits == 32:
                return 0xbc, d, d, 0, 0, f"mov32 r{d}, r{d}"
            if bits < 32:
                return ALU["&"], d, 0, 0, value - 1, f"r{d} &= {value - 1}"
    if _small(value) and (value or op in PURE):
        return base, d, 0, 0, value, f"r{d} {NAMES[base]}= {value}"
    return op, d, replacement, 0, 0, f"r{d} {NAMES[base]}= r{replacement}"


def _expression_key(base, left, right):
    """Exact word identities in operand order. The caller checks totality."""
    return base, left, right


def _region(code, start, end, entries, erase):
    # Each fresh object is a distinct, unknown word. Only exact constants
    # use integers. An old value survives only while a holder still has it.
    regs = {r: object() for r in TEMPS}
    age = {r: -1 for r in TEMPS}
    slots, expressions = {}, {}

    def holder(value):
        return min((r for r in TEMPS if regs[r] == value), key=age.get, default=None)

    def source(r):
        return holder(regs[r]) if r in regs else r

    pc = start
    while pc < end:
        i = pc
        pc += 1
        row = code[i]
        op, d, s, off, imm, _ = row
        if op in BRANCH:
            code[i] = _compare(row, regs, source)
            continue
        if op == ST:
            slots[off] = regs.get(s, object())
            continue
        if op == 0:
            # The region can start in the middle of a literal at its scan limit.
            return
        if op == 0x18:
            if s or off or pc >= end or code[pc][:4] != (0, 0, 0, 0):
                return
            value = (imm & LOW) | ((code[pc][4] & LOW) << 32)
            pc += 1
        elif op == 0xb7:
            value = _immediate(imm)[0]
        elif op == MOV:
            value = regs.get(s, object())
        elif op == LD and s == FP:
            value = slots.setdefault(off, object())
        elif op in READ:
            # No equivalence between indirect reads, even at equal offsets.
            value = object()
        elif op in ARITH:
            right = regs.get(s, object()) if op & 8 else _immediate(imm)[0]
            if op & 8 and s in regs and d in regs and imm == 0:
                code[i] = _alu(row, right, source(s))
            # Only total scalar expressions can be replaced by a prior result.
            if op in PURE and d in regs:
                key = _expression_key(op & ~8, regs[d], right)
                value = expressions.setdefault(key, object())
            else:
                value = object()
        else:
            # Narrowing and shift operations redefine the destination.
            value = object()

        if d not in regs:
            continue
        available = holder(value)
        if available is not None and i not in entries:
            if regs[d] == value:
                erase.update(range(i, pc))
                continue
            code[i] = _move(d, available)
            if op == 0x18:
                erase.add(i + 1)
        elif op == LD and s == FP and _small(value):
            code[i] = 0xb7, d, 0, 0, value, f"mov r{d}, {value}"
        regs[d], age[d] = value, i


def reuse(c):
    if (c.verify_all or c.outlining or getattr(c, "leaves", None) or c.store_bounds
            or c.fixed_store_checks or getattr(c, "expired_loop_slots", None)):
        return
    if _live(c) is None:
        return
    entries = set(c.labels.values()) | set(c.repeat_bounds)
    boundaries = {i for _, i in c.sections}
    for i, (op, d, s, off, imm, _) in enumerate(c.insns):
        # Never infer a private slot's identity after an altered frame base
        # or relocate calls whose displacement has already been resolved.
        if d == FP and (op in READ or op in ARITH or op in (MOV, 0xb7, 0x18, 0x67, 0x77, 0xbc)):
            return
        if op == 0x85 and s == 1 and imm:
            return
        if op == 0x18 and (s or off or i + 1 >= len(c.insns)
                           or c.insns[i+1][:4] != (0, 0, 0, 0)
                           or i + 1 in entries or i + 1 in boundaries):
            return
    previous = c.insns
    c.insns = previous.copy()
    erase = set()
    for start, end in _regions(c, protect_bases=True, reads=range(len(previous)), operands=True):
        _region(c.insns, start, end, entries, erase)
    if erase:
        compact(c, erase)
    _retire(c)
    _retire_frame_values(c)
    if len(c.insns) == len(previous):
        c.insns = previous
