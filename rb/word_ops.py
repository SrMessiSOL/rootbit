"""Compact power-of-two literals after allocation and layout, before linking."""
from . import schedule
from .registers import BRANCH, effects, liveness, protected
from .sbpf import ALU, FP


def _replacement(row, reg, bits):
    op, dst, src, off, imm, _ = row
    if src != reg or dst == reg or not 0 <= dst < FP or off or imm:
        return None
    if op == ALU["*"] + 8:
        return 0x67, dst, 0, 0, bits, f"r{dst} <<= {bits}"
    if op == ALU["/"] + 8:
        return 0x77, dst, 0, 0, bits, f"r{dst} >>= {bits}"
    if op == ALU["%"] + 8:
        if bits == 32:
            return 0xbc, dst, dst, 0, 0, f"mov32 r{dst}, r{dst}"
        if bits == 31:
            return ALU["&"], dst, 0, 0, 0x7fffffff, f"r{dst} &= 2147483647"
    return None


def _uses(code, pc, live, entries, barriers):
    op, reg, src, off, lo, _ = code[pc]
    if (op != 0x18 or not 0 <= reg < FP or src or off or pc in barriers
            or pc+1 in barriers or pc+1 in entries or code[pc+1][:4] != (0, 0, 0, 0)):
        return None
    value = ((code[pc+1][4] & 0xffffffff) << 32) | (lo & 0xffffffff)
    if value < 1 << 31 or value & (value-1):
        return None
    # A prior pass can share one literal among multiple arithmetic users.
    # Either account for every use in this block or leave the entire run.
    bits = value.bit_length() - 1
    mask = 1 << reg
    changes = {}
    for i in range(pc+2, min(pc+66, len(code))):
        row = code[i]
        if i in entries or i in barriers or row[0] in BRANCH:
            return None
        reads, writes = effects(*row[:4])
        if writes & mask:
            return None
        if reads & mask:
            new = _replacement(row, reg, bits)
            if new is None:
                return None
            changes[i] = new
            if not live[i+1] & mask:
                return changes
    return None


def compact_words(c):
    """Keep guards, writes and unsupported code intact, even on a side exit."""
    if (c.verify_all or c.outlining or getattr(c, "leaves", None)
            or c.fixed_store_checks or c.store_bounds):
        return
    live = liveness(c)
    if live is None:
        return
    code = c.insns
    # Source locations inside a straight-line block are not jump targets.
    # A divmod pair commonly spans two such lines. The symbolic labels
    # cover all control transfers. Keep special sections and loop latches
    # as barriers, including a malformed marker splitting a wide literal.
    entries = set(c.labels.values()) | set(c.repeat_bounds)
    entries.update(i for name, i in c.sections if not name.startswith("line ")
                   or (i < len(code) and code[i][0] == 0))
    barriers = protected(c)
    skip = set()
    pc = 0
    while pc + 2 < len(code):
        changes = _uses(code, pc, live, entries, barriers)
        if not changes:
            pc += 1
            continue
        skip.update((pc, pc+1))
        for index, new in changes.items():
            code[index] = new
        # The liveness solution is for the original body. Do not overlap edits.
        pc = max(changes) + 1
    if skip:
        schedule.compact(c, skip)
