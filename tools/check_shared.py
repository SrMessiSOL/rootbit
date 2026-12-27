"""Closed shared regions containing a complete checked array read."""
from .check_writes import BRANCHES, instruction, require


def region(c, code, incoming, start, limit, retained, shared, slots, lo, end):
    """Decode each call separately. Never infer a caller's state from a peer."""
    sites = [r for r in getattr(c, "shared_ranges", ()) if r[0] <= lo and end <= r[1]]
    require(len(sites) == 1 and shared, "numeric selection split during outlining")
    first, last, length, index, rel = sites[0]
    require(first-1 in retained and last in retained, "adjacent numeric outlines")
    stub = start + retained[first-1]+1
    resume = start + retained[last]
    require(start < stub < resume < limit and resume-stub == length and 1 <= index < length,
            "invalid shared numeric stub")
    require(not any(incoming.get(i) for i in range(stub+1, stub+index+1)),
            "alternate shared call entrance")
    pc = stub+index
    entry = min(shared)+rel
    require(entry in shared and entry+last-first <= shared[entry], "unknown numeric callee")
    stop = shared[entry]
    for j in range(stub, pc-1):
        require(code[j] in ((0x7b, 10, 0, -c.peak-8, 0), (0x7b, 10, 1, -c.peak-16, 0)),
                "invalid shared save")
    instruction(code, pc-1, 0xbf, 1, 10)
    instruction(code, pc, 0x85, 0, 1, 0, entry-pc-1)
    instruction(code, pc+1, 0x15, 0, 0, 1)
    instruction(code, pc+2, 0x95)
    require(pc+3 <= resume and not incoming.get(pc+1) and not incoming.get(pc+2),
            "invalid shared error propagation")
    for j in range(pc+3, resume):
        op, dst, src, off, imm = code[j]
        require(op == 0x79 and src == 10 and dst < 10 and imm == 0
                and -4096 <= off < -c.peak and off % 8 == 0, "invalid shared restore")
    bases = {a.reg for a in c.p.accounts.values() if a.reg is not None}
    # r1 must remain the original caller frame throughout the leaf. A
    # checked helper can access locals but not alter saved ABI pointers.
    for j in range(entry, stop):
        op, dst, src, off, imm = code[j]
        if j > entry:
            require(all(entry <= p < stop for p in incoming.get(j, ())),
                    "alternate shared numeric entrance")
        if op in BRANCHES:
            require(entry < j+1+off < stop, "branch outside shared leaf")
        elif op == 0x7b:
            require(dst == 1 and -4096 <= off <= -8 and off % 8 == 0
                    and off not in slots, "shared store outside private frame")
        elif op in (0x79, 0x71, 0x69, 0x61):
            require(dst not in bases and 2 <= dst < 10 and src != 10, "changed shared base")
            if src == 1:
                require(-4096 <= off <= -8 and off % 8 == 0 and off not in slots,
                        "invalid shared frame read")
        elif op not in (0, 0x95):
            require((op in (0x18, 0xb7, 0xbf) or op & 7 in (4, 7))
                    and dst not in bases and dst not in (1, 10), "unexpected shared instruction")
    return pc, entry, stop, entry+lo-first, entry+end-first, resume
