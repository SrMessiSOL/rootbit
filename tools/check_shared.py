"""Closed shared regions containing a complete checked array read."""
from .check_writes import BRANCHES, instruction, require


def leaf(c, code, incoming, first, last, entry, stop, slots, bias):
    """Compare a physical procedure to this caller's original instructions.

    Only frame references, local branch displacements and terminal rejection
    targets can change. Compare every rebased slot to the original caller
    offset rather than guessing a common frame from one representative.
    """
    bases = {a.reg for a in c.p.accounts.values() if a.reg is not None}
    errors = {name: status for status, name in c.failures.items()}
    failures, outputs = {}, set()
    tail = entry + last - first
    require(tail + 2 <= stop <= len(code), "truncated shared procedure")
    for j in range(entry+1, stop):
        require(all(entry <= p < tail for p in incoming.get(j, ())),
                "alternate shared numeric entrance")
    for j in range(entry, tail):
        op, d, s, off, imm, _ = c.insns[first+j-entry]
        imm = (imm + (1 << 31)) % (1 << 32) - (1 << 31)
        if op in BRANCHES:
            if off in errors:
                status = errors[off]
                dst = j + 1 + code[j][3]
                require(dst == failures.setdefault(status, dst), "inconsistent shared error")
            else:
                dst = entry + c.labels[off] - first
                require(entry < dst <= tail, "branch outside shared leaf")
            off = dst-j-1
        elif op == 0x7b:
            word = code[j][3]+bias
            require(d == 10 and -c.peak <= word <= -8 and word % 8 == 0
                    and word not in slots, "shared store outside private frame")
            d, off = 1, off-bias
        elif op:
            require(2 <= d < 10 and d not in bases and op not in (0x85, 0x95),
                    "unexpected shared instruction")
            outputs.add(d)
            if s == 10:
                require(op == 0x79 and -c.peak <= off <= -8 and off % 8 == 0,
                        "invalid shared frame read")
                s, off = 1, off-bias
            else:
                require(op in (0x18, 0xb7, 0xbf, 0x79, 0x71, 0x69, 0x61)
                        or op & 7 in (4, 7), "unsupported shared computation")
        instruction(code, j, op, d, s, off, imm)

    # The only extra stores are the outputs needed by the union of callers.
    # Their physical addresses must be disjoint from both the original frame
    # and this stub's two possible register saves.
    exports = {}
    while tail < stop and code[tail][0] == 0x7b:
        _, _, reg, disp, _ = instruction(code, tail, 0x7b, 1, None, None)
        slot = disp+bias
        require(reg in outputs and reg not in exports and slot not in exports.values()
                and -4096 <= slot <= -c.peak-24 and slot % 8 == 0,
                "invalid shared output slot")
        exports[reg] = slot
        tail += 1
    instruction(code, tail, 0xb7)
    instruction(code, tail+1, 0x95)
    tail += 2
    for status, dst in failures.items():
        require(status > 0 and dst == tail, "invalid shared rejection target")
        if status >= 1 << 31:
            require(status % (1 << 32) == 0, "unsupported shared status")
            instruction(code, dst, 0x18)
            instruction(code, dst+1, 0, imm=status >> 32)
            tail += 1
        else:
            instruction(code, dst, 0xb7, imm=status)
        instruction(code, tail+1, 0x95)
        tail += 2
    require(tail == stop, "unexpected shared suffix")
    return outputs, exports


def region(c, code, incoming, start, limit, retained, shared, slots, lo, end, live):
    """Decode each call separately. Never infer a caller's state from a peer."""
    sites = [r for r in getattr(c, "shared_ranges", ()) if r[0] <= lo and end <= r[1]]
    require(len(sites) == 1 and shared, "numeric selection split during outlining")
    first, last, length, index, rel = sites[0]
    require(first-1 in retained and last in retained, "adjacent numeric outlines")
    stub = start + retained[first-1]+1
    resume = start + retained[last]
    require(start < stub < resume < limit and resume-stub == length and 1 <= index < length,
            "invalid shared numeric stub")
    pc = stub+index
    require(all(not incoming.get(i) or i == pc+3 and incoming[i] == [pc+1]
                for i in range(stub+1, resume)), "alternate shared call entrance")
    entry = min(shared)+rel
    require(entry in shared and entry+last-first <= shared[entry], "unknown numeric callee")
    stop = shared[entry]
    mask = live[last] if live is not None else -1
    saved = [(r, -c.peak-8*(r+1)) for r in (0, 1) if mask & (1 << r)]
    for j, (reg, slot) in enumerate(saved, stub):
        require(slot >= -4096, "invalid shared save")
        instruction(code, j, 0x7b, 10, reg, slot)
    frame = stub + len(saved)
    instruction(code, frame, 0xbf, 1, 10)
    require(pc-frame in (1, 2), "invalid shared frame setup")
    bias = 0
    if pc-frame == 2:
        bias = instruction(code, frame+1, 0x07, 1, imm=None)[4]
        require(0 < abs(bias) < 4096 and bias % 8 == 0, "invalid shared frame adjustment")
    instruction(code, pc, 0x85, 0, 1, 0, entry-pc-1)
    instruction(code, pc+1, 0x15, 0, 0, 1)
    instruction(code, pc+2, 0x95)
    outputs, exports = leaf(c, code, incoming, first, last, entry, stop, slots, bias)
    needed = sorted(r for r in outputs if mask & (1 << r))
    require(exports.keys() >= set(needed), "missing shared output")
    restores = [(r, exports[r]) for r in needed] + saved[::-1]
    require(pc+3+len(restores) == resume, "invalid shared restore count")
    for j, (reg, slot) in enumerate(restores, pc+3):
        instruction(code, j, 0x79, reg, 10, slot)
    return pc, entry, stop, entry+lo-first, entry+end-first, resume, bias
