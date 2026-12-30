"""Keep a final scalar result in registers after a successful fixed-layout fold."""
from .fixed_layout import plan
from .registers import BRANCH, READ, WRITE, effects, liveness, word
from .sbpf import FP, LOAD, STORE
from .schedule import compact


def promote(c):
    """Recover a private full-word spill with a unique final reload.

    Recheck canonical layout before using disjoint r1 and r10 addressing.
    No slot observer, alternate entry or nonterminal exit may intervene.
    The frame word must die at the reload. Preserve the destination value
    for every continuation unless its only use is a single output store.
    """
    code = c.insns
    failures = set(c.failures.values())
    if c.write_sections or c.repeat_bounds or c.verify_all:
        return
    shape = plan(code, failures, c.labels)
    if shape is None or shape[0]:
        return
    external = {pc for pc, (op, _, s, *_) in enumerate(code) if op in READ and s == 1}
    live = liveness(c, external)
    if live is None:
        return
    entries = set(c.labels.values())
    erase, floor = set(), 0
    for pc in range(len(code) - 1):
        op, dst, base, slot, _, _ = code[pc]
        if (op != LOAD[8] or base != FP or not word(slot)
                or pc <= floor or pc in entries or pc + 1 in entries):
            continue
        store, addr, src, offset, _, _ = code[pc + 1]
        if live[pc + 1] & word(slot):
            continue
        direct = (store in WRITE and addr == 1 and src == dst
                  and not live[pc + 2] & (1 << dst))

        # Restrict the search to short, disjoint instruction intervals.
        touched = changed = 0
        for start in range(pc - 1, max(floor, pc - 32) - 1, -1):
            k, d, s, off, _, _ = code[start]
            if (k, d, off) == (STORE[8], FP, slot):
                if not direct:
                    # Reconstruct the exact original reload destination.
                    # In particular, an early copy cannot cross even a
                    # read of the old destination on a rejecting path.
                    if not changed & (1 << s):
                        erase.add(start)
                        if s == dst:
                            erase.add(pc)
                        else:
                            code[pc] = (0xbf, dst, s, 0, 0, f"mov r{dst}, r{s}")
                    elif not touched & (1 << dst):
                        code[start] = (0xbf, dst, s, 0, 0, f"mov r{dst}, r{s}")
                        erase.add(pc)
                    else:
                        break
                    floor = pc + 1
                    break
                keep = s
                if changed & (1 << s):
                    # The source was clobbered. Snapshot it in a register
                    # untouched here and dead on entry and at the output.
                    busy = touched | live[start] | live[pc + 2] | (1 << dst)
                    keep = next((r for r in range(2, 10) if not busy & (1 << r)), None)
                    if keep is None:
                        break
                    code[start] = (0xbf, keep, s, 0, 0, f"mov r{keep}, r{s}")
                else:
                    erase.add(start)
                width = next(size for size, opcode in STORE.items() if opcode == store)
                text = f"st{8*width} [r1+{offset}], r{keep}"
                code[pc + 1] = (store, 1, keep, offset, 0, text)
                erase.add(pc)
                floor = pc + 2
                break
            if (start in entries or k == 5 or k in BRANCH and off not in failures
                    or k in READ and s == FP and off == slot):
                break
            uses, defs = effects(k, d, s, off)
            touched |= uses | defs
            changed |= defs
    if erase:
        compact(c, erase)
