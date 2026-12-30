"""Allocate short-lived aligned frame words after the checked scalar passes."""
import re

from .registers import ARITH, BRANCH, READ, effects, liveness, protected, word
from .sbpf import FP, LOAD, STORE
from .schedule import compact

LD, ST, MOV = LOAD[8], STORE[8], 0xbf
# Leave the input pointer, frame base and account registers alone.
TEMPS = (0, 2, 3, 4, 5)
POOL = sum(1 << reg for reg in TEMPS)


def _effect(op, d, s, off):
    # The preceding optional pass emits immediate shifts and low-word moves.
    if op in (0x67, 0x77):
        return 1 << d, 1 << d
    if op == 0xbc:
        return 1 << s, 1 << d
    return effects(op, d, s, off)


def _outside_reads(c):
    # Only intact, emitter-marked input reads are known to be outside
    # the frame. Every other indirect read exposes the entire frame.
    marks = getattr(c, "input_loads", {})
    return {pc for pc, row in enumerate(c.insns) if marks.get(id(row)) is row}


def _live(c):
    return liveness(c, _outside_reads(c), effect=_effect)


def _regions(c, *, protect_bases=False, reads=(), operands=False):
    """Single entry with fallthrough. Only operand substitution accepts forward side exits."""
    entries = set(c.labels.values())
    blocked = protected(c) | set(c.repeat_bounds)
    # A register copy of an account pointer does not replace the explicit
    # reload that a linked account proof can require. Make these barriers
    # for promotion, register renaming and final forwarding alike.
    if protect_bases or getattr(c, "source_reuse", False):
        program = getattr(c, "p", None)
        bases = {a.slot for group in (getattr(program, "accounts", {}),
                                      getattr(program, "group", {}),
                                      getattr(c, "lookup_accounts", {}))
                 for a in group.values() if getattr(a, "slot", None) is not None}
        blocked.update(pc for pc, (op, d, s, off, _, _) in enumerate(c.insns)
                       if off in bases and (op == ST and d == FP or op == LD and s == FP))
    failures = set(c.failures.values())
    start = 0
    for pc, (op, d, s, off, imm, _) in enumerate(c.insns):
        valid = (op in ARITH or op in (MOV, 0xb7, 0x67, 0x77)
                 or operands and op in (0x18, 0)
                 or op == 0xbc and d == s and off == imm == 0
                 or op == LD and s == FP and word(off)
                 or op in READ and s != FP and d != FP and pc in reads
                 or op == ST and d == FP and word(off)
                 or op in BRANCH and op != 5 and (off in failures or
                    operands and off in c.labels and c.labels[off] > pc))
        if pc in blocked or not valid:
            if start < pc:
                yield start, pc
            start = pc + 1
        elif pc in entries or pc - start == 128:
            if start < pc:
                yield start, pc
            start = pc
    if start < len(c.insns):
        yield start, len(c.insns)


def _move(dst, src):
    return MOV, dst, src, 0, 0, f"mov r{dst}, r{src}"


def _promote(code, lo, hi, live):
    # A store creates a new lifetime. Every use up to the last reload
    # must be an aligned, direct, full-word read, including on other paths.
    pending = {}
    intervals = []
    for pc in range(lo, hi):
        op, _, src, off, _, _ = code[pc]
        if op == ST:
            pending[off] = [pc]
        elif op == LD and src == FP and off in pending:
            pending[off].append(pc)
            if not live[pc + 1] & word(off):
                intervals.append(pending.pop(off))

    busy = []
    for pc in range(lo, hi):
        uses, defs = _effect(*code[pc][:4])
        busy.append(uses | defs)
    for run in intervals:
        first, last = run[0], run[-1]
        free = POOL & ~live[first]
        for i in range(first-lo, last-lo+1):
            free &= ~busy[i]
        if not free:
            continue
        reg = free.bit_length() - 1
        for i in range(first-lo, last-lo+1):
            busy[i] |= 1 << reg
        code[first] = _move(reg, code[first][2])
        for pc in run[1:]:
            code[pc] = _move(code[pc][1], reg)


def _rename(code, lo, hi, old, new):
    # Only register operands, never immediate fields or unused encoding bits.
    token = re.compile(rf"\br{old}\b")
    for pc in range(lo, hi):
        op, d, s, off, imm, text = code[pc]
        if d == old and op != ST:
            d = new
        if s == old and (op in (MOV, 0xbc, ST) or op & 8 and op in ARITH | BRANCH):
            s = new
        code[pc] = op, d, s, off, imm, token.sub(f"r{new}", text)


def _coalesce(code, lo, pc, hi, live):
    """Return the end of the edited range or None. Never split a lifetime."""
    _, dst, src, *_ = code[pc]
    if dst not in TEMPS or src not in TEMPS:
        return None
    d, s = 1 << dst, 1 << src
    if dst == src or not live[pc+1] & d:
        return pc
    # Retain the source register until the copied value dies. If the
    # destination is mutated, the source must itself be dead before that.
    for j in range(pc+1, hi):
        uses, defs = _effect(*code[j][:4])
        if (uses | defs) & s or (defs & d and live[j] & s):
            break
        if not live[j+1] & d:
            _rename(code, pc+1, j+1, dst, src)
            return j

    # Alternatively write the producer directly into the destination.
    # It must define the source independently of the old source value.
    if not live[pc+1] & s:
        for j in range(pc-1, lo-1, -1):
            uses, defs = _effect(*code[j][:4])
            if (uses | defs) & d:
                break
            if defs & s and not uses & s:
                _rename(code, j, pc, src, dst)
                return pc
    return None


def _reuse_sources(c, *, through_reads=False):
    """Forward residual reloads without allocating a scratch register."""
    entries = set(c.labels.values())
    copies, stores = {}, set()
    # An indirect load may observe the frame but cannot change it. Only
    # equality propagation can cross an unmarked read. The load itself
    # keeps its original address, destination and emitter identity.
    reads = range(len(c.insns)) if through_reads else ()
    for lo, hi in _regions(c, protect_bases=True, reads=reads):
        regs = {r: object() for r in TEMPS}
        slots, writers = {}, {}
        for pc in range(lo, hi):
            op, d, s, off, _, _ = c.insns[pc]
            # A token denotes a particular 64-bit value, never a register
            # number. A copy can outlive a redefinition of its source.
            if op == ST:
                slots[off] = regs.get(s, object())
                writers[off] = pc
            elif op == LD and s == FP and d in regs:
                value = slots.setdefault(off, object())
                src = d if regs[d] is value else next((r for r in TEMPS if regs[r] is value), None)
                if src is not None:
                    copies[pc] = _move(d, src)
                    if off in writers and writers[off] not in entries:
                        stores.add(writers[off])
                regs[d] = value
            elif op == MOV and d in regs and s in regs:
                regs[d] = regs[s]
            else:
                _, defs = _effect(op, d, s, off)
                if defs & (1 << FP):
                    break
                if d in regs and defs & (1 << d):
                    regs[d] = object()
    if not copies:
        return

    # Compute liveness on the forwarded code, keeping all stores until
    # every remaining use (including a backedge or alias) has been seen.
    original = c.insns
    c.insns = original.copy()
    for pc, row in copies.items():
        c.insns[pc] = row
    live = _live(c)
    if live is None:
        c.insns = original
        return
    skip = {pc for pc in stores if not live[pc+1] & word(original[pc][3])}
    for lo, hi in _regions(c, protect_bases=True):
        start = lo
        for pc in range(lo, hi):
            if pc < start or pc not in copies:
                continue
            end = _coalesce(c.insns, start, pc, hi, live)
            if end is not None:
                skip.add(pc)
                start = end + 1
    if skip:
        compact(c, skip)
    else:
        c.insns = original


def _retire_frame_values(c):
    """Drop dead full-word transfers, including overwritten private spills.

    A store retained for a load in a previous round can become dead when
    the load's last user goes away. Recompute the whole control flow before
    each round. Never erase a partial access, indirect read or guard.
    """
    for _ in range(3):
        live = _live(c)
        if live is None:
            return
        entries = set(c.labels.values())
        skip = set()
        for lo, hi in _regions(c, protect_bases=True):
            for pc in range(lo, hi):
                op, d, s, off, _, _ = c.insns[pc]
                if pc in entries:
                    continue
                if op == ST and s in TEMPS:
                    if not live[pc+1] & word(off):
                        skip.add(pc)
                elif op in (LD, MOV) and d in TEMPS and not live[pc+1] & (1 << d):
                    skip.add(pc)
        if not skip:
            return
        compact(c, skip)


def _coalesce_moves(c):
    # Moving a spill to a register can make both the save and the reload
    # redundant. Recompute liveness between rounds, using disjoint edits
    # within each round. Never insert or move an instruction across a guard.
    for _ in range(3):
        live = _live(c)
        if live is None:
            return
        skip = set()
        for lo, hi in _regions(c):
            start = lo
            for pc in range(lo, hi):
                if pc < start or c.insns[pc][0] != MOV:
                    continue
                end = _coalesce(c.insns, start, pc, hi, live)
                if end is not None:
                    skip.add(pc)
                    start = end + 1
        if not skip:
            break
        compact(c, skip)


def promote(c):
    if (c.verify_all or c.outlining or getattr(c, "leaves", None) or c.store_bounds
            or c.fixed_store_checks or getattr(c, "expired_loop_slots", None)):
        return
    live = _live(c)
    if live is None:
        return
    for lo, hi in _regions(c):
        _promote(c.insns, lo, hi, live)
    _coalesce_moves(c)
    if not getattr(c, "source_reuse", False):
        return
    _reuse_sources(c)
    if not getattr(c, "frame_values", False):
        return

    # Complete the baseline first. A longer live range introduced earlier
    # can occupy the register that would have removed a local pair of moves.
    # Prefer an existing equal register over allocating a new one.
    _reuse_sources(c, through_reads=True)
    reads = _outside_reads(c)
    if reads:
        live = _live(c)
        if live is None:
            return
        for lo, hi in _regions(c, protect_bases=True, reads=reads):
            if not reads.isdisjoint(range(lo, hi)):
                _promote(c.insns, lo, hi, live)
        _coalesce_moves(c)
    _retire_frame_values(c)
