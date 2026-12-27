"""Local final-word obligations for the two traversals of a serialized account list."""
from functools import lru_cache

from tools.check_keys import Window
from tools.check_writes import relocate_site, require


@lru_cache(maxsize=256)
def prove_walk(capacity):
    """Assume the ABI gives a mapped full record or an eight-byte duplicate."""
    import z3 as z

    top = 1 << 64
    base, length, offset, left = z.Ints("base length offset remaining")
    step = 10336 + ((length + 7) / 8) * 8
    valid = z.And(length >= 32, offset <= length-32)
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(base >= 0, length >= 0, base + step < top, offset >= 0, offset < top,
               1 <= left, left <= capacity)
    for example in (length == 0, z.And(valid, offset+32 == length),
                    offset == top-1, left == capacity):
        require(solver.check(example) == z.sat, "missing lookup witness")
    claims = z.And(length+10343 < top, step == ((length+10343) / 8) * 8,
                   base+8 <= base+step, base+88+length <= base+step,
                   0 <= left-1, left-1 < left, (left-1 == 0) == (left == 1),
                   valid == (offset+32 <= length),
                   z.Implies(valid, z.And(base+offset < top,
                                          base+offset+88+32 <= base+88+length)))
    require(solver.check(z.Not(claims)) == z.unsat, "unproved lookup step")


def advance(w):
    w.take(0x79, 2, 1, 80)
    w.take(0x07, 2, imm=10343)
    w.take(0x57, 2, imm=-8)
    w.take(0x0f, 1, 2)


def check_binding(code, incoming, first, stop, slot):
    """The only entrance is the successful fallthrough after the binding."""
    for pc in range(first, stop):
        require(all(first <= origin < stop for origin in incoming.get(pc, ())),
                f"external jump into lookup body at PC {pc}")
        op, dst, _, disp, _ = code[pc]
        if dst == 10 and op & 7 in (2, 3):
            width = {0: 4, 8: 2, 16: 1, 24: 8}[op & 0x18]
            require(disp+width <= slot or disp >= slot+8, "overwritten lookup binding")


def inspect_lookups(c, code, incoming, *, start, size, retained):
    if not c.p.remaining or c.p.remaining[2] not in ("lookup", "owned_group"):
        return []
    tail, cap, _ = c.p.remaining
    prove_walk(cap)
    count = len(c.p.accounts)
    end = start + size
    slots = [c.extra, c.start_extra, c.in_data, c.pid]
    slots.extend(a.slot for a in c.p.accounts.values() if a.slot is not None and not a.alias)
    require(len(set(slots)) == len(slots)
            and all(-4096 <= s <= -8 and s % 8 == 0 for s in slots), "invalid lookup frame")
    sections = {name: (pc, following) for (name, pc), (_, following)
                in zip(c.sections, c.sections[1:])}

    def window(name):
        require(name in sections, "unmapped lookup")
        lo, hi = sections[name]
        a, b = relocate_site([lo, hi], start, retained, start, end, incoming, "lookup")
        return Window(code, a, b, False, end), lo

    def latch(w, origin, reg, loop):
        if cap > 1:
            w.take(0x17, reg, imm=1)
            require(c.repeat_bounds.get(origin+w.pc-w.start) == cap-1, "wrong lookup budget")
            w.branch(0x55, reg, 0, loop)

    require(start+5 <= end and not any(incoming.get(pc) for pc in range(start+1, start+5)),
            "invalid lookup count entrance")
    head = Window(code, start, start+5, False, end)
    head.take(0x79, 2, 1)
    head.reject(0xa5, 2, 0, 1, count)
    head.reject(0x25, 2, 0, 1, count+cap)
    head.take(0x17, 2, imm=count)
    head.take(0x7b, 10, 2, c.extra)
    w, origin = window("lookup tail")
    w.take(0x7b, 10, 1, c.start_extra)
    w.take(0x79, 3, 10, c.extra)
    w.branch(0x15, 3, 0, w.stop)
    loop = w.pc
    w.take(0x71, 2, 1)
    w.branch(0x55, 2, 0, loop+7, 255)
    advance(w)
    w.branch(0x05, 0, 0, loop+8)
    w.take(0x07, 1, imm=8)
    latch(w, origin, 3, loop)
    require(w.pc == w.stop, "unexpected account walk")
    if c.p.remaining[2] == "owned_group":
        from tools.check_induction import inspect_passes
        return inspect_passes(c, code, incoming, start, end, retained, w.stop, slots)

    sites = []
    status = c.abi_errors.get
    active = None
    prior = None
    for pos, (line, row) in enumerate(c.p.body):
        if row[0] == "__rbi_endlookup":
            name = f"line {line} __rbi_endlookup"
            require(active is not None and name in sections, "missing lookup boundary")
            pc = sections[name][0]
            if retained is not None:
                pc = retained.get(pc)
            require(pc is not None and sites[-1]["end"] <= start+pc <= end, "split lookup body")
            sites[-1]["scope_end"] = start+pc
            check_binding(code, incoming, sites[-1]["end"], start+pc, active.slot)
            active = None
        if row[0] != "__rbi_lookup":
            continue
        _, alias, name, source, mode, arg, length, error, *_ = row
        require(active is None and name == tail and alias in c.lookup_accounts, "missing lookup")
        src, view = c.p.accounts[source], c.lookup_accounts[alias]
        active = view
        require(-4096 <= view.slot <= -8 and view.slot % 8 == 0 and view.slot not in slots,
                "invalid lookup slot")
        w, origin = window(f"line {line} __rbi_lookup")
        if w.stop-w.pc == 2:
            require(prior is not None and mode == "field" and "mut" not in src.flags
                    and prior[2:7] == row[2:7] and sites[-1]["scope_end"] == w.start
                    and not incoming.get(w.start), "unproved lookup reuse")
            slot = c.lookup_accounts[prior[1]].slot
            require(slot != view.slot and view.size == int(length), "invalid reused slot")
            w.take(0x79, 1, 10, slot)
            w.take(0x7b, 10, 1, view.slot)
            sites.append(dict(account=alias, source=source, tail=tail, capacity=cap, size=view.size,
                              ir_line=line, pc=w.start, end=w.stop, reused=prior[1]))
            prior = row
            continue
        prior = row
        record = c.record_accesses.get(pos)
        if record:
            from tools.check_induction import check_address
            require(mode == "offset", "invalid record key")
            w.pc, proof = check_address(c, code, incoming, pos, w.pc, src, arg, 32, start, end, retained)
            offset = 88+record.offset
        elif mode == "offset":
            disp = w.take(0x79, 2, 10, None)[3]
            require(-4096 <= disp <= -8 and disp % 8 == 0, "invalid key offset slot")
        if not record:
            if src.reg is None:
                w.take(0x79, 4, 10, src.slot)
            else:
                w.take(0xbf, 4, src.reg)
        if mode == "offset" and not record:
            w.take(0x79, 3, 4, 80)
            w.reject(0xa5, 3, 0, 13, 32)
            w.take(0x17, 3, imm=32)
            w.reject(0x2d, 2, 3, 13)
            w.take(0x0f, 4, 2)
            offset = 88
        elif mode != "offset":
            offset, kind = src.lookup(arg)
            require(mode == "field" and kind == "pubkey", "invalid key source")
        w.take(0x79, 1, 10, c.start_extra)
        w.take(0x79, 5, 10, c.extra)
        missing = status("custom." + str(int(error)), int(error))
        w.reject(0x15, 5, 0, missing)
        loop = w.pc
        w.take(0x71, 2, 1)
        w.reject(0x55, 2, 0, status("duplicate."+tail, status("alias", 2)), 255)
        for i in range(0, 32, 8):
            w.take(0x79, 2, 4, offset+i)
            w.take(0x79, 3, 1, 8+i)
            w.branch(0x5d, 2, 3, loop+15)
        w.branch(0x05, 0, 0, loop + (22 if cap > 1 else 16))
        if cap > 1:
            advance(w)
            latch(w, origin, 5, loop)
        w.reject(0x05, 0, 0, missing)
        w.take(0x79, 4, 10, c.pid)
        for i in range(0, 32, 8):
            w.take(0x79, 2, 1, 40+i)
            w.take(0x79, 3, 4, i)
            w.reject(0x5d, 2, 3, status("owner."+tail, 9))
        w.take(0x79, 2, 1, 80)
        w.reject(0x55, 2, 0, status("size."+tail, 6), int(length))
        w.take(0x7b, 10, 1, view.slot)
        require(w.pc == w.stop and view.size == int(length), "inconsistent lookup binding")
        sites.append(dict(account=alias, source=source, tail=tail, capacity=cap, size=view.size,
                          ir_line=line, pc=w.start, loop=loop, end=w.stop))
        if record:
            sites[-1]["induction"] = proof
    require(active is None and sites and len(sites) == len(c.lookup_accounts), "missing lookup sites")
    return sites
