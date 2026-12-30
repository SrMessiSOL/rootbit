"""Fold exact input addresses into sBPF displacements after allocation."""
from .registers import ARITH, BRANCH, READ, WRITE, word
from .sbpf import ALU, FP, LOAD, STORE
from .schedule import compact


def plan(code, failures, labels):
    """Return a complete rewrite, or decline without changing any instruction.

    On the surviving path each tracked register or negative frame slot holds
    input_base + delta in the original. The new r1 stays at input_base.
    Untracked values are identical. A pointer may only be copied, advanced,
    saved privately or used to address the same byte. It cannot escape.
    """
    address = {1: 0}
    skip, replace, incoming = set(), {}, {}
    for pc, (op, d, s, off, imm, _) in enumerate(code):
        if pc in incoming and incoming.pop(pc) != address:
            return
        if op in BRANCH:
            if (op != 5 and d in address) or (op & 8 and s in address):
                return
            # Error edges overwrite r0 with a literal and return. Other
            # forward edges must agree with *every* predecessor on exact
            # pointers, even if we overestimate fallthrough after a jump.
            if off not in failures:
                target = labels.get(off)
                if target is None or not pc < target <= len(code):
                    return
                if target < len(code) and code[target][0] == 0:
                    return
                if target in incoming:
                    if incoming[target] != address:
                        return
                else:
                    incoming[target] = address.copy()
            continue
        if op == ALU["+"] and d in address:
            if not 0 <= imm < 32768 or address[d] + imm >= 32768:
                return
            address[d] += imm
            skip.add(pc)
            continue
        if op == 0xbf and s in address and d != FP:
            address[d] = address[s]
            skip.add(pc)
            continue
        if op in READ or op in WRITE:
            read = op in READ
            base, value = (s, d) if read else (d, s)
            if value == FP or (read and value == 1):
                return
            if base == FP:
                # No partial accesses or indirect stack addresses anywhere.
                if op not in (LOAD[8], STORE[8]) or not word(off):
                    return
                source, dest = (off, value) if read else (value, off)
                if source in address:
                    address[dest] = address[source]
                    skip.add(pc)
                else:
                    address.pop(dest, None)
                continue
            if base not in address or (not read and value in address):
                return
            delta = address[base] + off
            if not 0 <= delta < 32768:
                return
            if read:
                address.pop(value, None)
                bits = 8 * next(k for k, v in LOAD.items() if v == op)
                replace[pc] = (op, value, 1, delta, 0, f"ld{bits} r{value}, [r1+{delta}]")
            else:
                bits = 8 * next(k for k, v in STORE.items() if v == op)
                replace[pc] = (op, 1, value, delta, 0, f"st{bits} [r1+{delta}], r{value}")
            continue
        if op == 0 and pc and code[pc - 1][0] == 0x18:
            continue
        if d in (1, FP) or s == FP:
            return
        if op in ARITH:
            if d in address or (op & 8 and s in address):
                return
        elif op not in (0x18, 0xb7, 0xbf):
            return
        address.pop(d, None)
    return skip, replace


def fold(c):
    if (not (c.optimize and c.typed_integers and c.typed_ranges and c.p.accounts)
            or c.outlining or c.write_sections or c.repeat_bounds or c.verify_all
            or c.fixed_store_checks
            or c.ratios or getattr(c, "leaves", None) or c.indexed or c.native_loops
            or c.p.pdas or c.p.remaining or c.dispatch_tail or c.counted_input
            or c.allow_trailing_input or c.header_rules or c.token_creation
            or any(a.size is None or a.alias or a.target or a.pinned or a.interface
                   or not a.flags <= {"owned", "mut", "signer"}
                   for a in c.p.accounts.values())):
        return
    result = plan(c.insns, set(c.failures.values()), c.labels)
    if result:
        skip, replace = result
        for pc, insn in replace.items():
            c.insns[pc] = insn
        compact(c, skip)
        if getattr(c, "result_words", False):
            from .result_words import promote
            promote(c)
