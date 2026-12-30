"""Fold consecutive unsigned word operations after register allocation."""
from .registers import BRANCH, protected
from .sbpf import ALU, FP
from .schedule import compact


def _distance(row):
    """Positive for left shifts, negative for logical right shifts, zero for barriers."""
    op, dst, src, off, imm, _ = row
    if not 0 <= dst < FP or src or off:
        return 0
    if op in (0x67, 0x77) and 0 < imm < 64:
        return imm if op == 0x67 else -imm
    # Multiplication wraps at 64 bits. Unsigned division rounds down.
    # Restrict factors to positive, exactly representable signed immediates.
    if op in (ALU["*"], ALU["/"]) and 1 < imm < 1 << 31 and not imm & (imm - 1):
        bits = imm.bit_length() - 1
        return bits if op == ALU["*"] else -bits
    return 0


def compact_shifts(c):
    """Keep each run's original entry and erase only unobservable intermediate values."""
    if (c.verify_all or c.outlining or getattr(c, "leaves", None) or c.store_bounds
            or c.fixed_store_checks or getattr(c, "expired_loop_slots", None)):
        return
    code = c.insns
    if any(op in BRANCH and target not in c.labels and target not in c.failures.values()
           for op, _, _, target, _, _ in code):
        return
    entries = set(c.labels.values()) | {pc for _, pc in c.sections}
    blocked = protected(c) | set(c.repeat_bounds)
    skip = set()
    pc = 0
    while pc + 1 < len(code):
        distance = _distance(code[pc])
        if not distance or pc in blocked:
            pc += 1
            continue
        reg = code[pc][1]
        end = pc + 1
        while (end < len(code) and end not in entries and end not in blocked
               and code[end][1] == reg):
            step = _distance(code[end])
            if distance == 32 and step == -32:
                # (x << 32) >> 32 extracts the low word. Order matters.
                distance = 0
                end += 1
                break
            if distance * step <= 0 or abs(distance + step) >= 64:
                break
            distance += step
            end += 1
        if end > pc + 1:
            if distance:
                op, symbol = (0x67, "<<") if distance > 0 else (0x77, ">>")
                code[pc] = (op, reg, 0, 0, abs(distance), f"r{reg} {symbol}= {abs(distance)}")
            else:
                code[pc] = (0xbc, reg, reg, 0, 0, f"mov32 r{reg}, r{reg}")
            skip.update(range(pc + 1, end))
        pc = end
    if skip:
        compact(c, skip)
