"""Check private induction slots and lifted record addresses after linking."""
import ast
from functools import lru_cache

from .check_writes import account_base, instruction, relocate_site, require


def loop_span(c, pos):
    line, row = c.p.body[pos]
    require(row[0] == "for", "expected a counted loop")
    depth = 1
    for last, words in c.p.body[pos+1:]:
        depth += int(words[0] in ("while", "for")) - int(words[0] == "done")
        if not depth:
            break
    require(not depth, "missing counted latch")
    labels = dict(c.sections)
    return labels[f"line {line} for"], labels[f"line {last} done"]


def protect(code, lo, hi, slots):
    for pc in range(lo, hi):
        op, d, _, off, _ = code[pc]
        if d == 10 and op & 7 in (2, 3):
            width = {0: 4, 8: 2, 16: 1, 24: 8}[op & 0x18]
            require(all(off+width <= slot or slot+8 <= off for slot in slots),
                    f"induction slot overwritten at PC {pc}")


def induction(c, code, incoming, pos, start, limit, retained, *, group=False):
    """Zero initialization, single increment, unsigned strict bound, no other entries."""
    lo, done = loop_span(c, pos)
    cap = int(c.p.body[pos][1][-1])
    steps = (5 if group else 4) if cap > 1 else 0
    a, latch, stop = relocate_site([lo, done, done+steps], start, retained,
                                   start, limit, incoming, "record loop")
    init = a+2 if group else a
    if group:
        instruction(code, a, 0x79, 2, 10, c.extra)
        instruction(code, a+1, 0x15, 2, off=stop-a-2)
    instruction(code, init, 0xb7, 2)
    slot = instruction(code, init+1, 0x7b, 10, 2, None)[3]
    require(-4096 <= slot <= -8 and slot % 8 == 0, "invalid induction slot")
    header = init+2
    require(header <= latch and not any(incoming.get(j) for j in range(a+1, header)),
            "alternate loop initialization")
    if steps:
        instruction(code, latch, 0x79, 2, 10, slot)
        instruction(code, latch+1, 0x07, 2, imm=1)
        instruction(code, latch+2, 0x7b, 10, 2, slot)
        if group:
            instruction(code, latch+3, 0x79, 3, 10, c.extra)
            instruction(code, latch+4, 0xad, 2, 3, header-stop)
        else:
            instruction(code, latch+3, 0xa5, 2, off=header-stop, imm=cap)
        require(c.repeat_bounds.get(done+steps-1) == cap-1
                and not any(incoming.get(j) for j in range(latch+1, stop)),
                "invalid record latch")
    protect(code, header, latch, [slot])
    return a, header, latch, stop, slot


def inspect_wire(c, code, incoming, start, options, source):
    """Reconstruct each affine input bound and check every dispatch entrance."""
    from rb.record_bounds import Access

    step = options["group_input_strides"][source]
    base, head = len(c.p.accounts), c.p.input_size
    cap = c.p.remaining[1]
    require(0 < step < 2**31 and head + step*cap < 2**64, "bad record stride")
    jumps = incoming.get(start, ())
    if options.get("long_dispatch"):
        require(len(jumps) == 1, "unexpected group call")
        stub, = jumps
        instruction(code, stub, 0x85, src=1, imm=start-stub-1)
        require(code[stub-1][0] == 0x95, "group stub fallthrough")
        jumps = incoming.get(stub, ())
    require(jumps, "missing group entrance")
    for j in jumps:
        require(j >= 7 and not any(incoming.get(k) for k in range(j-6, j+1)),
                "alternate group span entrance")
        instruction(code, j, 0x05, off=None)
        instruction(code, j-7, 0xa5, 2, off=None, imm=base)
        instruction(code, j-6, 0x25, 2, off=None, imm=base+cap)
        instruction(code, j-5, 0xbf, 4, 2)
        instruction(code, j-4, 0x17, 4, imm=base)
        instruction(code, j-3, 0x27, 4, imm=step)
        instruction(code, j-2, 0x07, 4, imm=head)
        failure = j + instruction(code, j-1, 0xad, 5, 4, off=None)[3]
        require(j < failure < start, "unexpected instruction error target")
        code_value = c.abi_errors.get("instruction", 8)
        if code_value < 2**31:
            instruction(code, failure, 0xb7, imm=code_value)
        else:
            instruction(code, failure, 0x18, imm=code_value & 0xffffffff)
            failure += 1
            instruction(code, failure, 0, imm=code_value >> 32)
        instruction(code, failure+1, 0x95)

    for site in c.wire_proofs:
        loop, pos = site["loop"], site["statement"]
        a, b, width = site["scale"], site["offset"], site["width"]
        require(loop in c.ordered_passes and loop < pos < len(c.p.body)
                and site["stride"] == step and site["header"] == head
                and 0 <= a <= step and width in (1, 8) and 0 <= b <= head + step - width,
                "inconsistent owned input span")
        name = c.p.body[loop][1][1]
        row = c.p.body[pos][1]
        expr = row[-1]
        require(row[0] == "let" and isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                and expr.func.id == ("wire8" if width == 1 else "wire64") and len(expr.args) == 1
                and all(words[0] in ("let", "require") for _, words in c.p.body[loop+1:pos]),
                "unexpected owned input expression")
        spec = Access(loop, name, cap, a, b, None, "wire")
        source_formula(c, spec, pos, expr.args[0])


def source_formula(c, spec, pos, index):
    """Derive the two endpoints independently from dominating immutable definitions."""
    row = c.p.body[spec.loop][1]
    require((0 if spec.origin == "wire" else 1) < spec.count <= 65535, "incorrect index domain")
    if spec.origin == "loop":
        require(len(row) == 7 and row[1] == spec.name and int(row[-1]) == spec.count,
                "incorrect induction domain")
    terms = {spec.name: (0, 1)}
    branches = []

    def pair(expr):
        if isinstance(expr, ast.Name):
            return terms.get(expr.id)
        if isinstance(expr, ast.Constant) and type(expr.value) is int and expr.value >= 0:
            return expr.value, expr.value
        if isinstance(expr, ast.BinOp):
            lhs, rhs = pair(expr.left), pair(expr.right)
            if lhs is None or rhs is None:
                return None
            if isinstance(expr.op, ast.Add):
                return lhs[0]+rhs[0], lhs[1]+rhs[1]
            if isinstance(expr.op, ast.Mult) and (lhs[0] == lhs[1] or rhs[0] == rhs[1]):
                return lhs[0]*rhs[0], lhs[1]*rhs[1]

    for _, words in c.p.body[spec.loop+1:pos]:
        if words[0] in ("if", "for", "while"):
            branches.append(terms.copy())
        elif words[0] == "else":
            terms = branches[-1].copy()
        elif words[0] in ("done", "end"):
            require(branches, "record outside induction scope")
            terms = branches.pop()
        elif words[0] == "let":
            v = pair(words[-1])
            if v and max(v) < 2**64:
                terms[words[1]] = v
    derived = pair(index) if spec.origin == "wire" else terms.get(index)
    require(derived == (spec.offset, spec.offset+spec.stride),
            "record address disagrees with IR")


@lru_cache(maxsize=1024)
def prove_record(cap, stride, offset, width, extent):
    import z3 as z

    base, i = z.Ints("record_base record_index")
    top = 2**64
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(base >= 0, base+88+extent < top, i >= 0, i < cap)
    require(solver.check(i == 0) == z.sat and solver.check(i == cap-1) == z.sat,
            "missing record boundary")
    ptr = base+i*stride
    require(solver.check(z.Not(z.And(i+1 < top, i*stride < top, base <= ptr, ptr < top,
                                    base+88 <= ptr+88+offset,
                                    ptr+88+offset+width <= base+88+extent))) == z.unsat,
            "unproved record bound")


def length_gate(c, spec, code, incoming, read, account, start, limit, retained):
    """Validate the dominating checked equality on the actual length word."""
    from .check_keys import Window

    i = spec.guard
    line, row = c.p.body[i]
    before, decl = c.p.body[i-1]
    expr, test = decl[-1], row[1]
    require(decl[0] == "let" and row[0] == "require" and i < spec.loop
            and isinstance(expr, ast.Call) and ast.unparse(expr) == f"data_len({account.name})"
            and isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
            and test.left.id == decl[1] and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
            and isinstance(test.comparators[0], ast.Constant), "invalid length guard")
    extent = test.comparators[0].value
    status = c.abi_errors.get("custom."+row[3], int(row[3])) if len(row) == 4 else 13
    sections = dict(c.sections)
    after, next_row = c.p.body[i+1]
    a, b = relocate_site([sections[f"line {before} let"], sections[f"line {after} {next_row[0]}"]],
                         start, retained, start, limit, incoming, "record extent")
    reg, at = account_base(code, a, account)
    w = Window(code, at, b, False, limit)
    w.take(0x79, 2, reg, 80)
    if code[w.pc][0] == 0x7b:
        snap = w.take(0x7b, 10, 2, None)[3]
        if code[w.pc][0] == 0x79:
            w.take(0x79, 2, 10, snap)
    w.reject(0x55, 2, 0, status, extent)
    require(w.pc == b and b <= read, "incorrect extent guard")
    # Walk predecessors from this use. Other branches to terminal errors
    # after the loop do not reach it. The only cut is the checked fallthrough.
    seen, pending = set(), [read]
    while pending:
        dst = pending.pop()
        if dst in seen:
            continue
        seen.add(dst)
        require(start < dst < limit, "bypass of length guard")
        pending.extend(incoming.get(dst, ()))
        if dst != b and code[dst-1][0] not in (0x05, 0x95):
            pending.append(dst-1)
    return extent


def selection(c, spec, code, incoming, read, start, limit, retained):
    """Verify the selected private word, the establishing edge and its whole lifetime."""
    from .check_keys import Window
    from rb.typed_ranges import ordered_guard

    line, row = c.p.body[spec.loop]
    local = dict(c.sections)[f"line {line} {row[0]}"]
    require(retained is None, "selected frame crosses outlined region")
    at = start+local
    require(start <= at < read < limit, "selection outside handler")
    w = Window(code, at, read, False, limit)
    if spec.origin == "guard":
        require(row[0] == "require" and isinstance(row[1], ast.Compare), "missing index guard")
        test = ordered_guard(c.p.body, spec.loop, row[1]) or row[1]
        require(len(test.ops) == 1 and isinstance(test.ops[0], ast.Lt)
                and isinstance(test.left, ast.Name) and test.left.id == spec.name
                and isinstance(test.comparators[0], ast.Constant)
                and test.comparators[0].value == spec.count, "wrong selection predicate")
        status = c.abi_errors.get("custom."+row[3], int(row[3])) if len(row) == 4 else 13
        if code[at][0] == 0x35:
            require(at > start and not incoming.get(at), "alternate selection guard entrance")
            slot = instruction(code, at-1, 0x7b, 10, 2, None)[3]
        else:
            slot = w.take(0x79, 2, 10, None)[3]
        w.reject(0x35, 2, 0, status, spec.count)
    else:
        expr = row[-1]
        require(spec.origin == "remainder" and row[0] == "let" and row[1] == spec.name
                and isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Mod)
                and isinstance(expr.right, ast.Constant) and expr.right.value == spec.count,
                "wrong remainder predicate")
        w.take(0x79, 2, 10, None)
        if code[w.pc][0] == 0x97:
            w.take(0x97, 2, imm=spec.count)
        else:
            w.take(0xb7, 3, imm=spec.count)
            w.reject(0x15, 3, 0, 11)
            w.take(0x9f, 2, 3)
        slot = w.take(0x7b, 10, 2, None)[3]
    require(-4096 <= slot <= -8 and slot % 8 == 0, "invalid selection slot")
    # Local compares and checked arithmetic may branch within the span.
    # Every predecessor of the protected span must pass through the gate.
    require(not any(incoming.get(j) for j in range(at+1, w.pc))
            and all(w.pc <= src < read for j in range(w.pc, read+1)
                    for src in incoming.get(j, ())),
            "alternate entry after index selection")
    require(not any(code[j][0] == 0x85 for j in range(w.pc, read)),
            "call after index selection")
    protect(code, w.pc, read, [slot])
    return at, slot


def check_address(c, code, incoming, pos, pc, account, index, width, start, limit, retained):
    spec = c.record_accesses[pos]
    require(account.flags <= {"owned", "mut", "signer", "prefix"} and not account.alias
            and spec.stride > 0 and spec.offset >= 0, "invalid record base")
    extent = account.size if account.size is not None else account.minimum
    if spec.guard is not None:
        extent = length_gate(c, spec, code, incoming, pc, account, start, limit, retained)
    source_formula(c, spec, pos, index)
    prove_record(spec.count, spec.stride, spec.offset, width, extent)
    if spec.origin == "loop":
        _, header, latch, _, slot = induction(c, code, incoming, spec.loop, start, limit, retained)
        require(header <= pc < latch, "read outside record loop")
        evidence = dict(loop=header, latch=latch)
    else:
        gate, slot = selection(c, spec, code, incoming, pc, start, limit, retained)
        evidence = dict(gate=gate, origin=spec.origin)
    instruction(code, pc, 0x79, 4, 10, slot)
    pc += 1
    if spec.stride != 1:
        instruction(code, pc, 0x27, 4, imm=spec.stride)
        pc += 1
    reg, pc = account_base(code, pc, account)
    instruction(code, pc, 0x0f, 4, reg)
    return pc+1, dict(**evidence, count=spec.count, stride=spec.stride,
                      offset=spec.offset, extent=extent, slot=slot)


def inspect_passes(c, code, incoming, start, limit, retained, tail_end, slots):
    """Match the actual record walk. Only the first full pass needs metadata checks."""
    from .check_keys import Window

    group, capacity, _ = c.p.remaining
    member, = c.p.group.values()
    require(member.slot not in slots and -4096 <= member.slot <= -8 and member.slot % 8 == 0,
            "invalid group slot")
    status = c.abi_errors.get
    stride = 10336 + ((member.size+7) & ~7)
    require(1 <= capacity <= 255 and 0 < member.size <= 32767-88 and capacity*stride < 2**32,
            "invalid group extent")
    passes = []
    for pos in c.ordered_passes:
        first, header, latch, end, slot = induction(
            c, code, incoming, pos, start, limit, retained, group=True)
        require(tail_end <= first and slot not in slots+[member.slot]
                and int(c.p.body[pos][1][-1]) == capacity, "bad group counter")
        protect(code, tail_end, end, [c.extra, c.start_extra])
        # No path from the entry to a later pass can bypass the initial
        # traversal. Its zero edge skips subsequent bodies by the same count.
        if passes:
            require(first >= passes[-1]["end"] and all(
                origin >= passes[0]["start"] for pc in range(passes[0]["end"], first+1)
                for origin in incoming.get(pc, ())), "bypass of group validation")
        w = Window(code, header, latch, False, limit)
        w.take(0x79, 1, 10, c.start_extra)
        w.take(0x79, 2, 10, slot)
        w.take(0x27, 2, imm=stride)
        w.take(0x0f, 1, 2)
        validate = not passes or code[w.pc][0] == 0x71
        if validate:
            w.take(0x71, 2, 1)
            w.reject(0x55, 2, 0, status("duplicate."+group, 2), 255)
            w.take(0x71, 2, 1, 2)
            w.reject(0x55, 2, 0, status("mut."+member.name, 4), 1)
            w.take(0x79, 4, 10, c.pid)
            for j in range(0, 32, 8):
                w.take(0x79, 2, 1, 40+j)
                w.take(0x79, 3, 4, j)
                w.reject(0x5d, 2, 3, status("owner."+member.name, 9))
            w.take(0x79, 2, 1, 80)
            w.reject(0x55, 2, 0, status("size."+member.name, 6), member.size)
        w.take(0x7b, 10, 1, member.slot)
        require(not any(incoming.get(j) for j in range(header+1, w.pc)),
                "alternate group binding entrance")
        protect(code, w.pc, latch, [member.slot])
        for pc in range(header, latch):
            op, _, src, off, _ = code[pc]
            require(op != 0x85 or src == 1, "external call inside owned pass")
            if op & 7 == 5 and op not in (0x85, 0x95):
                dst = pc+1+off
                require(w.pc <= dst <= latch or dst >= start+dict(c.sections)["returns"],
                        "incomplete group traversal")
        passes.append(dict(account=member.name, capacity=capacity, size=member.size, stride=stride,
                           start=first, header=header, binding=w.pc-1, latch=latch, end=end,
                           validate=validate))
    require(passes, "missing owned group pass")
    return passes
