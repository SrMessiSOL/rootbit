"""Late scalar facts on checked code, before symbolic branches are linked.

A fact is (bits necessarily set, bits possibly set). Keys are registers or
negative offsets of aligned private words. An absent key is unconstrained.
Branch instructions, traps, memory operations and their order stay intact.
"""
from .frame_registers import TEMPS, _live
from .machine_ssa import OutsideSubset, before_link
from .machine_ssa_ranges import intervals
from .registers import ARITH, BRANCH, READ, WRITE, protected, word
from .sbpf import ALU, FP, JUMPS, LOAD, STORE
from .schedule import compact

MASK = (1 << 64) - 1
LOW = (1 << 32) - 1
UNKNOWN = (0, MASK)
WIDTHS = {op: (1 << (8 * width)) - 1 for width, op in LOAD.items()}
NAMES = {v: k for k, v in ALU.items()}
PURE = {ALU[k] + mode for k in ("+", "-", "*", "&", "|", "^") for mode in (0, 8)}


def _literal(n):
    return n & MASK, n & MASK


def _immediate(n):
    # Sign extension of a 32-bit immediate, independent of its spelling.
    return _literal(((n & LOW) ^ (1 << 31)) - (1 << 31))


def _set(state, key, value):
    if value == UNKNOWN:
        state.pop(key, None)
    else:
        state[key] = value


def _join(a, b):
    result = {}
    for k in a.keys() & b.keys():
        _set(result, k, (a[k][0] & b[k][0], a[k][1] | b[k][1]))
    return result


def _alu(base, left, right):
    """Return the result fact and whether the instruction is an identity."""
    a, b = left
    x, y = right
    if base == ALU["&"]:
        return (a & x, b & y), b & ~x == 0
    if base == ALU["|"]:
        return (a | x, b | y), y & ~a == 0
    if base == ALU["^"]:
        return ((a & ~y) | (x & ~b), (b & ~x) | (y & ~a)), y == 0
    if base in (ALU["+"], ALU["-"]) and y == 0:
        return left, True
    if base in (ALU["*"], ALU["/"]) and x == y == 1:
        return left, True
    if base == ALU["%"] and b < x:
        return left, True
    if base in (ALU["/"], ALU["%"]) and not x:
        return UNKNOWN, False  # Preserve a possible zero-divisor trap.
    if a == b and x == y:
        if base == ALU["+"]:
            return _literal(a + x), False
        if base == ALU["-"]:
            return _literal(a - x), False
        if base == ALU["*"]:
            return _literal(a * x), False
        if base == ALU["/"]:
            return _literal(a // x), False
        if base == ALU["%"]:
            return _literal(a % x), False
    return UNKNOWN, False


def _arm(state, op, d, s, imm, taken):
    """An equality is true on one edge only. Keep both edges in the CFG."""
    base = op & ~8
    if (base not in (JUMPS["=="], JUMPS["!="]) or taken != (base == JUMPS["=="])
            or not op & 8 and not 0 <= imm < 1 << 31):
        return state
    result = state.copy()
    other = state.get(s, UNKNOWN) if op & 8 else _immediate(imm)
    left = state.get(d, UNKNOWN)
    fact = (left[0] | other[0], left[1] & other[1])
    if not fact[0] & ~fact[1]:
        _set(result, d, fact)
        if op & 8:
            _set(result, s, fact)
    return result


def _forward(c):
    code = c.insns
    entries = set(c.labels.values()) | set(c.repeat_bounds)
    boundaries = {pc for _, pc in c.sections}
    blocked = protected(c) | set(c.repeat_bounds)
    failures = set(c.failures.values())
    headers = {c.labels[off] for pc, (op, _, _, off, _, _) in enumerate(code)
               if op in BRANCH and off in c.labels and c.labels[off] <= pc}
    state, incoming, erase, changes = {}, {}, set(), {}
    pc = 0
    while pc < len(code):
        i = pc
        pc += 1
        op, d, s, off, imm, _ = code[i]
        if i in incoming:
            state = _join(state, incoming.pop(i))
        if i in headers or i in blocked:
            state.clear()
        if op in BRANCH:
            if off not in failures and c.labels[off] > i:
                target = c.labels[off]
                arm = _arm(state, op, d, s, imm, True)
                incoming[target] = _join(incoming[target], arm) if target in incoming else arm.copy()
            # Unknown facts on unreachable fallthrough are conservative.
            state = {} if op == 5 else _arm(state, op, d, s, imm, False)
            continue
        if i in blocked:
            continue
        if op in WRITE:
            if op == STORE[8] and d == FP and word(off):
                _set(state, off, state.get(s, UNKNOWN))
            else:
                # A partial or indirect write may alias any saved word.
                state = {k: v for k, v in state.items() if k >= 0}
            continue
        if d >= FP:
            state.clear()
            continue
        if op in READ:
            fact = (0, WIDTHS[op])
            if op == LOAD[8] and s == FP and word(off):
                fact = state.get(off, UNKNOWN)
            _set(state, d, fact)
            continue

        left = state.get(d, UNKNOWN)
        identity = False
        editable = d in TEMPS and i not in entries
        if op == 0x18:
            if s or off:
                return False
            if (pc >= len(code) or code[pc][:4] != (0, 0, 0, 0)
                    or pc in entries or pc in boundaries or pc in blocked):
                return False  # Reject a split literal before committing any edit.
            out = _literal(((code[pc][4] & LOW) << 32) | (imm & LOW))
            if editable and out == _immediate(imm):
                signed = ((imm & LOW) ^ (1 << 31)) - (1 << 31)
                changes[i] = (0xb7, d, 0, 0, signed, f"mov r{d}, {signed}")
                erase.add(pc)
            pc += 1
        elif op == 0xb7:
            out = _immediate(imm)
        elif op == 0xbf:
            out = state.get(s, UNKNOWN)
            identity = d == s
        elif op == 0xbc and d == s and off == imm == 0:
            out = (left[0] & LOW, left[1] & LOW)
            identity = left[1] <= LOW
        elif op in (0x67, 0x77) and s == off == 0 and 0 <= imm < 64:
            out = tuple((v << imm) & MASK if op == 0x67 else v >> imm for v in left)
            identity = imm == 0
        elif op in ARITH and off == 0:
            base = op & ~8
            rhs = state.get(s, UNKNOWN) if op & 8 else _immediate(imm)
            out, identity = _alu(base, left, rhs)
            if (editable and op & 8 and op in PURE and rhs[0] == rhs[1] < 1 << 31):
                value = rhs[0]
                changes[i] = (base, d, 0, 0, value, f"r{d} {NAMES[base]}= {value}")
        else:
            state.clear()  # Calls, exits and unsupported operations.
            continue
        if editable and (identity or out == left and out[0] == out[1]):
            erase.update(range(i, pc))
        _set(state, d, out)

    for i, row in changes.items():
        code[i] = row
    if erase:
        compact(c, erase)
    return True


def _retire(c):
    # Constant operands can leave their suppliers dead. Never discard memory
    # operations, control transfers, or potentially trapping arithmetic.
    for _ in range(3):
        live = _live(c)
        if live is None:
            return
        blocked = protected(c) | set(c.labels.values()) | set(c.repeat_bounds)
        bounds = {pc for _, pc in c.sections}
        erase = set()
        for pc, (op, d, s, off, imm, _) in enumerate(c.insns):
            if pc in blocked or d not in TEMPS:
                continue
            end = pc + 1
            if op == 0x18:
                if (end >= len(c.insns) or end in blocked or end in bounds
                        or c.insns[end][:4] != (0, 0, 0, 0)):
                    continue
                end += 1
            elif not (op in PURE or op in (0xb7, 0xbf)
                      or op == 0xbc and d == s and off == imm == 0
                      or op in (0x67, 0x77) and s == off == 0 and 0 <= imm < 64):
                continue
            if not live[end] & (1 << d):
                erase.update(range(pc, end))
        if not erase:
            return
        # On supported bodies, independently account for all uses including
        # phi operands. SSA can only veto the original liveness decision.
        graph = before_link(c)
        if graph is not None and any(version in graph.used for pc in erase
                                     for version in graph.writes.get(pc, {}).values()):
            return
        compact(c, erase)


def _loop_identities(c):
    """Drop low masks or positive constant remainders proved redundant.

    Check all paths including zero trips and every latch. A fixed point
    must hold regardless of the declared number of trips. Analyze the
    unmodified body first, then compact one batch of independent identities.
    """
    if not c.repeat_bounds:
        return
    blocked = (protected(c) | set(c.labels.values()) | set(c.repeat_bounds)
               | {pc for _, pc in c.sections})
    candidates = {}
    last = max(c.repeat_bounds)
    for pc, (op, dst, src, off, imm, _) in enumerate(c.insns):
        if op in (*WRITE, 0x7a) and dst != FP and pc <= last:
            return  # An indirect write could invalidate a saved word.
        if (pc not in blocked and dst in TEMPS and not off and not src
                and 0 < imm < 1 << 31 and pc < last):
            if op == ALU["&"] and imm & (imm + 1) == 0:
                candidates[pc] = dst, imm
            elif op == ALU["%"]:
                candidates[pc] = dst, imm - 1
    if not candidates:
        return
    resolved = before_link(c, with_code=True)
    if resolved is None:
        return
    code, graph = resolved
    try:
        facts = intervals(code, graph)
    except OutsideSubset:
        return
    erase = {pc for pc, (dst, limit) in candidates.items()
             if pc in facts and facts[pc][dst][1] <= limit}
    if erase:
        compact(c, erase)


def simplify(c):
    if (c.verify_all or c.outlining or getattr(c, "leaves", None) or c.store_bounds
            or c.fixed_store_checks or getattr(c, "expired_loop_slots", None)):
        return
    if _live(c) is None:
        return
    if _forward(c):
        _loop_identities(c)
        _retire(c)
