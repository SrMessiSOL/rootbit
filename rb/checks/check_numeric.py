"""Check fixed numeric array addresses from the ABI cursor to the final linked load/store."""
import ast
from functools import lru_cache

from rb.collections import AT
from rb.language import expression
from .check_keys import Window
from .check_writes import BRANCHES, relocate_site, require, scalar


@lru_cache(maxsize=256)
def prove_span(offset, count, width, write):
    """Lift the guard, optional scale, pointer add and physical displacement."""
    import z3 as z

    base, index, witness = z.Ints("span_base span_index span_witness")
    top = 1 << 64
    end = base + offset + count * width
    delta = index * width
    ptr = base + delta
    at = ptr + offset
    valid = index < count
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(base >= 0, end < top, index >= 0, index < top)
    for case in (index == 0, index == count-1, index == count, index == top-1):
        require(solver.check(case) == z.sat, "missing numeric boundary witness")
    fits = z.And(delta >= 0, delta < top, base <= ptr, ptr < top,
                 base + offset <= at, at + width <= end)
    require(solver.check(valid != fits) == z.unsat, "unproved numeric bounds")
    if write:
        memory = z.Array("span_pre", z.IntSort(), z.BitVecSort(8))
        value = z.BitVec("span_value", width*8)
        after = memory
        for i in range(width):
            after = z.Store(after, at+i, z.Extract(8*i+7, 8*i, value))
        outside = z.Or(witness < at, witness >= at+width)
        readback = z.Concat(*(after[at+i] for i in reversed(range(width)))) if width > 1 else after[at]
        require(solver.check(valid, readback != value) == z.unsat, "unproved numeric readback")
        require(solver.check(valid, outside, after[witness] != memory[witness]) == z.unsat,
                "unproved numeric write frame")


def uses_index(row):
    return AT in row or any(isinstance(n, ast.Name) and n.id == AT
                            for t in row if isinstance(t, ast.AST) for n in ast.walk(t))


def declared(program):
    """Match each lowered numeric access independently of machine code selection."""
    require(not any(uses_index(seeds) for _, _, seeds in program.pdas),
            "unsupported numeric index in PDA")
    for line, row in program.body:
        if not uses_index(row):
            continue
        write = row[0] == AT
        if write:
            require(row[-2] == "=" and not uses_index(row[-1:]), "unexpected numeric assignment")
            node = expression(row[:-2])
        else:
            require(row[0] == "let" and len(row) == 4, "expected scalar array temporary")
            node = row[-1]
        require(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == AT and len(node.args) == 3 and not node.keywords
                and not uses_index(node.args), "unexpected numeric selection")
        first, length, index = node.args
        require(isinstance(length, ast.Constant) and type(length.value) is int
                and 1 <= length.value <= 1024 and isinstance(index, ast.Name), "invalid numeric span")
        if isinstance(first, ast.Name):
            require(not write, "numeric input must be read-only")
            account = None
            fields, name, header, extent = program.inputs, first.id, 0, program.input_size
        else:
            require(isinstance(first, ast.Attribute) and isinstance(first.value, ast.Name)
                    and first.value.id in program.accounts, "unknown numeric base")
            account = program.accounts[first.value.id]
            require(not write or {"owned", "mut"} <= account.flags, "invalid numeric destination")
            fields, name, header = account.fields, first.attr, 88
            extent = account.size if account.size is not None else account.minimum
        count = length.value
        require(name.endswith("__0") and name in fields, "missing first numeric element")
        off, kind = fields[name]
        require(kind in ("u8", "u64"), "unsupported numeric width")
        width = 1 if kind == "u8" else 8
        require(header <= off and off + width * count <= header + extent
                and all(fields.get(name[:-1] + str(i)) == (off+i*width, kind) for i in range(count))
                and name[:-1] + str(count) not in fields, "noncontiguous numeric span")
        yield line, account, off, count, width, write


def prelude(compiler, code, incoming, start, end, limit):
    """Match the serialized ABI walk before treating a base as a capability."""
    p = compiler.p
    require(not (p.pdas or p.group or p.remaining or compiler.dispatch_tail or compiler.counted_input),
            "unsupported numeric ABI")
    require(all(not incoming.get(i) for i in range(start+1, end)),
            "entry inside numeric ABI")
    status = compiler.abi_errors.get
    win = Window(code, start, end, False, limit)
    win.take(0x79, 2, 1)
    win.reject(0x55, 2, 0, 1, len(p.accounts))
    win.take(0x07, 1, imm=8)
    bases = {}
    slots = {compiler.in_data, compiler.pid}
    require(slots == {-8, -16} and compiler.in_data == -8, "unexpected ABI slots")
    for i, a in enumerate(p.accounts.values()):
        require(not (a.alias or a.interface or a.pinned or a.target)
                and a.flags <= {"owned", "mut", "signer", "prefix"}, "unsupported numeric account")
        win.take(0x71, 2, 1)
        win.reject(0x55, 2, 0, status("alias", 2), 255)
        bases[a.name] = win.pc
        if i < 4:
            require(a.reg == 6+i and a.slot is None, "invalid account register")
            win.take(0xbf, 6+i, 1)
        else:
            require(a.reg is None and a.slot is not None and a.slot not in slots
                    and -4096 <= a.slot <= -8 and a.slot % 8 == 0, "invalid account slot")
            slots.add(a.slot)
            win.take(0x7b, 10, 1, a.slot)
        for flag, pos in (("signer", 1), ("mut", 2)):
            if flag in a.flags:
                win.take(0x71, 2, 1, pos)
                win.reject(0x55, 2, 0, status(flag+"."+a.name, 2+pos), 1)
        win.take(0x79, 2, 1, 80)
        size_error = status("size."+a.name, 6)
        if a.size is not None:
            win.reject(0x55, 2, 0, size_error, a.size)
            win.take(0x07, 1, imm=10336 + ((a.size+7) & ~7))
        else:
            if a.minimum:
                win.reject(0xa5, 2, 0, size_error, a.minimum)
            win.take(0x07, 2, imm=10343)
            win.take(0x57, 2, imm=-8)
            win.take(0x0f, 1, 2)
    win.take(0x79, 2, 1)
    win.reject(0xa5 if compiler.allow_trailing_input else 0x55, 2, 0,
               status("instruction", 8), p.input_size)
    win.take(0x07, 1, imm=8)
    bases[None] = win.pc
    win.take(0x7b, 10, 1, compiler.in_data)
    if compiler.allow_trailing_input:
        win.take(0x0f, 1, 2)
    else:
        win.take(0x07, 1, imm=p.input_size)
    win.take(0x7b, 10, 1, compiler.pid)
    for a in p.accounts.values():
        if "owned" in a.flags:
            if a.slot is not None:
                win.take(0x79, 5, 10, a.slot)
            for j in range(0, 32, 8):
                win.take(0x79, 2, a.reg or 5, 40+j)
                win.take(0x79, 3, 1, j)
                win.reject(0x5d, 2, 3, status("owner."+a.name, 9))
    win.take(0x79, 0, 10, compiler.in_data)
    require(win.pc == end, "unexpected numeric prologue")
    return bases, slots


def verify_access(win, compiler, account, off, count, width, write, slots, frame=10, bias=0):
    """Follow r4 and an optional spill through a scalar assignment."""
    def local(slot):
        slot += bias
        require(-4096 <= slot <= -8 and slot % 8 == 0 and slot not in slots,
                "overlapping numeric slot")
        return slot

    # Prove the bound for every possible value of r2, including a forwarded index.
    if win.code[win.pc][0] == 0x79:
        local(win.take(0x79, 2, frame, None)[3])
    guard = win.pc
    win.reject(0x35, 2, 0, 13, count)
    if width == 8:
        win.take(0x27, 2, imm=8)
    if account is not None and account.reg is not None:
        win.take(0xbf, 4, account.reg)
    else:
        slot = compiler.in_data if account is None else account.slot
        require(slot in slots, "missing numeric base")
        win.take(0x79, 4, frame, slot-bias)
    win.take(0x0f, 4, 2)
    spill = None
    if write:
        if win.pc < win.stop and win.code[win.pc][0] == 0x7b:
            spill = local(win.take(0x7b, 10, 4, None)[3])
        # Load forwarding can leave the save in place but remove its reload.
        reload = spill is not None and win.code[win.stop-2][:3] == (0x79, 4, 10)
        rhs_end = win.stop - 1 - int(reload) - int(width == 1)
        require(win.pc < rhs_end, "missing numeric value")
        preserves = scalar(win.code, win.pc, rhs_end, slots | ({spill} if spill else set()))
        win.pc = rhs_end
        if width == 1:
            win.reject(0x25, 2, 0, 11, 255)
        if reload:
            win.take(0x79, 4, 10, spill)
        else:
            require(preserves, "lost numeric address")
        pc = win.pc
        win.take(0x73 if width == 1 else 0x7b, 4, 2, off)
    else:
        pc = win.pc
        win.take(0x71 if width == 1 else 0x79, 2, 4, off)
        if win.pc < win.stop:
            local(win.take(0x7b, frame, 2, None)[3])
    require(win.pc == win.stop, "unexpected numeric access suffix")
    prove_span(off, count, width, write)
    return pc, guard, spill


def preserve_bases(program, code, incoming, body, limit, sites, slots):
    """Walk all predecessors, including loop latches, until the verified ABI."""
    bases = {a.reg: a for a in program.accounts.values() if a.reg is not None}
    writes = {s["pc"] for s in sites if s["kind"] == "write"}
    calls = {s["call_pc"] for s in sites if "call_pc" in s}
    pending = [s.get("call_pc", s["pc"]) for s in sites]
    seen = set()
    while pending:
        pc = pending.pop()
        if pc in seen:
            continue
        seen.add(pc)
        require(body <= pc < limit, "unexpected numeric predecessor")
        op, d, s, off, imm = code[pc]
        if op in (0x73, 0x6b, 0x63, 0x7b):
            width = {0x73: 1, 0x6b: 2, 0x63: 4, 0x7b: 8}[op]
            if d == 10:
                require(-4096 <= off <= -width and
                        all(off+width <= slot or slot+8 <= off for slot in slots),
                        f"numeric ABI slot overwritten at PC {pc}")
            elif d in bases:
                account = bases[d]
                size = account.size if account.size is not None else account.minimum
                require({"mut", "owned"} <= account.flags and 88 <= off <= 88+size-width,
                        "unexpected direct account store")
            else:
                require(pc in writes, "unknown indirect store before numeric use")
        elif op not in BRANCHES and pc not in calls:
            require(op in (0, 0x79, 0x71, 0x69, 0x61, 0xb7, 0xbf, 0x18)
                    or (op == 0xbc and d == s and off == imm == 0)
                    or op & 0xf7 in (0x07, 0x17, 0x27, 0x37, 0x47, 0x57, 0x67, 0x77, 0x97, 0xa7),
                    f"unsupported numeric predecessor at PC {pc}")
            require(d not in bases and d < 10, f"numeric base overwritten at PC {pc}")
        pending.extend(incoming.get(pc, ()))
        if pc > body and code[pc-1][0] not in (0x05, 0x95):
            pending.append(pc-1)
    require(body in seen, "unreachable numeric sites")


def inspect_numeric(compiler, code, incoming, *, start, size, retained, shared=None):
    declarations = list(declared(compiler.p))
    if not declarations:
        return []
    bounds = {}
    for (name, pc), (_, end) in zip(compiler.sections, compiler.sections[1:]):
        if name.startswith("line "):
            line = int(name.split()[1])
            require(line not in bounds, "ambiguous numeric section")
            bounds[line] = pc, end
    require(bounds, "missing numeric body")
    limit = start + size
    first = next(iter(bounds.values()))[0]
    lo, body = relocate_site([0, first], start, retained, start, limit, incoming, "numeric ABI")
    require(lo == start, "moved numeric prologue")
    bases, slots = prelude(compiler, code, incoming, start, body, limit)
    live = None
    if retained and compiler.register_alloc:
        from rb.registers import liveness
        live = liveness(compiler)
    previous = body
    sites = []
    for line, account, offset, count, width, write in declarations:
        require(line in bounds, "unmapped numeric selection")
        origin, following = bounds[line]
        moved = retained is not None and origin not in retained
        bias = 0
        link = {}
        if moved:
            from .check_shared import region
            require(not write, "unsupported shared numeric address")
            link, entry, stop, lo, end, resume = region(
                compiler, code, incoming, start, limit, retained, shared, slots, origin, following, live)
            call, bias = link["call_pc"], link["frame_bias"]
            relocate_site([lo, end], 0, None, entry, stop, incoming, "shared numeric selection")
            require(call >= previous or sites and sites[-1].get("call_pc") == call
                    and sites[-1]["end"] <= lo, "unordered shared numeric access")
        else:
            lo, end = relocate_site(bounds[line], start, retained, previous, limit,
                                    incoming, "numeric selection")
            stop, resume = limit, end
        win = Window(code, lo, end, False, stop)
        pc, guard, spill = verify_access(win, compiler, account, offset, count, width, write,
                                        slots, 1 if moved else 10, bias)
        name = account.name if account is not None else None
        sites.append(dict(kind="write" if write else "read", account=name,
                          offset=offset - (88 if account is not None else 0),
                          width=width, capacity=count, ir_line=line, start=lo, end=end, pc=pc,
                          base_pc=bases[name], guard_pc=guard, spill=spill, **link))
        previous = resume
    preserve_bases(compiler.p, code, incoming, body, limit, sites, slots)
    return sites
