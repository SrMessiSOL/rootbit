"""Remove a fixed byte or word window test only on a proven fallthrough path."""

from .registers import ARITH, BRANCH, READ, word
from .sbpf import FP
from .schedule import compact


def elide(c):
    """Bound r2 and exact private copies after scheduling and allocation.

    Only an unsigned index check can create a fact. No assumptions about
    the source expression, account data or the initial stack are needed.
    """
    # Outlining changes control flow later. Native leaf calls retain raw PCs.
    if c.outlining or getattr(c, "leaves", None) or c.verify_all:
        return
    code = c.insns
    candidates = {id(guard): store for guard, store in c.fixed_store_checks}
    joins = set(c.labels.values())
    # Only the simple nonzero status + exit form is recognized after linking.
    failures = {label for status, label in c.failures.items() if 0 < status < 1 << 31}
    bounds = c.failures.get(13)
    if bounds is None or any(op in BRANCH and not isinstance(off, str)
                             for op, _, _, off, _, _ in code):
        return
    skip = set()
    slots = {}
    upper = None
    pending = None
    for pc, insn in enumerate(code):
        op, dst, src, off, imm, _ = insn
        if pc in joins:
            slots.clear()
            upper = pending = None
        if (op == 0x35 and dst == 2 and off == bounds and 0 < imm < 1 << 31):
            # Fallthrough from "if r2 >= count goto error 13".
            upper = imm - 1
            pending = None
            slots.clear()
            if pc and pc not in joins and code[pc-1][:3] == (0x79, 2, FP):
                slot = code[pc-1][3]
                if word(slot):
                    slots[slot] = upper
        elif id(insn) in candidates:
            if (op == 0x25 and dst == 2 and off == bounds and upper is not None
                    and upper <= imm < 1 << 31):
                skip.add(pc)
                pending = candidates[id(insn)]
            else:
                slots.clear()
                pending = None
            upper = None
        elif insn is pending and (op, dst, src) == (0x7b, 4, 2):
            # An account write cannot change private stack words. Do not
            # carry the RHS register or assumptions about account contents.
            upper = pending = None
        elif op == 0x7b and dst == FP and word(off):
            if src == 2 and upper is not None:
                slots[off] = upper
            else:
                slots.pop(off, None)
        elif op == 0x79 and dst == 2 and src == FP:
            upper = slots.get(off)
        elif op in (0x07, 0x27) and dst == 2 and upper is not None and 0 <= imm < 1 << 31:
            limit = upper + imm if op == 0x07 else upper * imm
            upper = limit if limit < 1 << 64 else None
        elif op in ARITH or op in READ or op in (0xb7, 0xbf, 0x18):
            if dst == 2:
                upper = None
        elif op == 0 and pc and code[pc-1][0] == 0x18:
            continue
        elif op in BRANCH and op != 5 and off in failures:
            continue
        else:
            # Includes calls, other account stores, partial writes and jumps.
            slots.clear()
            upper = pending = None
    if skip:
        compact(c, skip)
