"""A bounded homogeneous sequence of records with heterogeneous permissions."""

import ast
from .language import Account, check, address, fields, META, SPL
from .sbpf import FP
from .interfaces import advance


def declare(p, name, tail):
    if len(tail) >= 8 and tail[4] == "owned":
        check(tail[2].isdigit() and 1 <= int(tail[2]) <= 255, "invalid owned group capacity")
        member = Account(p.declare(tail[3]), flags={"owned", "mut"})
        member.fields, member.size = fields(tail[5:], 88)
        check(member.size and member.size <= 32767-88 and not set(member.fields).intersection(META),
              "invalid owned group fields")
        p.group[member.name] = member
        p.remaining = (name, int(tail[2]), "owned_group")
        return
    check(
        len(tail) >= 5 and tail[2].isdigit() and len(tail) % 2 == 1,
        "expected group limit and named roles",
    )
    limit = int(tail[2])
    check(1 <= limit <= 16, "group limit outside 1..16")
    for field, mode in zip(tail[3::2], tail[4::2]):
        check(mode in ("readonly", "writable", "token_write"), "unknown group permission")
        a = Account(p.declare(field))
        if mode != "readonly":
            a.flags.add("mut")
        if mode == "token_write":
            a.flags.add("token")
            a.size = 165
        p.group[field] = a
    p.remaining = (name, limit * len(p.group), "group")


def parse(c):
    if c.p.remaining[2] == "owned_group":
        from .lookup import parse_tail
        from .owner_call import group_safe
        check(not c.p.pdas and all(group_safe(row) and row[0] not in ("create_pda", "close_pda",
              "move_lamports", "close", "__rbi_close_owned") for _, row in c.p.body),
              "owned groups require complete passes without CPI on members or lifecycle effects")
        parse_tail(c, c.p.remaining[1])
        member, = c.p.group.values()
        member.slot = c.reserve(8)
        return
    c.cached_key = None
    stride = len(c.p.group)
    c.load(2, FP, c.extra)
    if stride > 1:
        c.mov(3, 2)
        c.alu("%", 3, stride)
        c.check("!=", 3, 0, 1)
        c.alu("/", 2, stride)
        c.store(FP, c.extra, 2)
    c.start_extra = c.reserve(8)
    c.store(FP, c.start_extra, 1)
    c.cursor = c.reserve(8)
    c.store(FP, c.cursor, 1)
    for a in c.p.group.values():
        a.slot = c.reserve(8)
    end = c.label()
    for i in range(c.p.remaining[1] // stride):
        c.load(2, FP, c.extra)
        c.branch("==", 2, i, end)
        for a in c.p.group.values():
            c.load(2, 1, 0, 1)
            c.check("!=", 2, 255, 2)
            if "mut" in a.flags:
                c.load(2, 1, 2, 1)
                c.check("!=", 2, 1, 4)
            if "token" in a.flags:
                c.load(2, 1, 80)
                c.check("!=", 2, 165, 6)
                c.key_constant(1, 40, address(SPL), 7)
                c.token_state(a)
            advance(c)
    c.mark(end)
    c.cached_key = None


def wire_prefix(c, index):
    """Prove spans only in the straight-line prefix of this owned group pass.

    At entry the linker has required header + n * stride bytes. The
    compiler-private counter i is in [0, n). A nonnegative affine offset
    a*i+b therefore fits when a <= stride and b+width <= header+stride.
    Keep evaluating the offset, including checked arithmetic, as before.
    """
    step = c.wire_stride
    if not step or not c.optimize or c.p.functions:
        return
    terms = {index: (1, 0)}

    from .record_bounds import affine
    for pos in range(c.body_index+1, len(c.p.body)):
        _, row = c.p.body[pos]
        if row[0] == "require":
            continue
        if len(row) != 4 or row[0] != "let" or row[2] != "=":
            break
        expr = row[3]
        if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                and expr.func.id in ("wire8", "wire64") and len(expr.args) == 1):
            offset = affine(expr.args[0], terms)
            width = 1 if expr.func.id == "wire8" else 8
            if offset and offset[0] <= step and offset[1]+width <= c.p.input_size+step:
                c.wire_sites[pos] = (expr, c.body_index, *offset, width)
        value = affine(expr, terms)
        if value and value[0] <= step and value[1] <= c.p.input_size + step:
            terms[row[1]] = value


def reuse(c):
    """A prior complete pass on the same immutable ABI headers."""
    return c.tail_used and c.optimize


def begin(c):
    if c.p.remaining[2] == "owned_group":
        check(len(c.loops) == 1 and not c.blocks, "expected complete owned group pass")
        a, = c.p.group.values()
        c.in_group = True
        c.load(1, FP, c.start_extra)
        c.load(2, FP, c.loops[-1][1])
        c.alu("*", 2, 10336 + ((a.size+7) & ~7))
        c.alu("+", 1, 2, reg=True)
        if not reuse(c):
            status = c.abi_errors.get
            c.load(2, 1, 0, 1)
            c.check("!=", 2, 255, status("duplicate."+c.p.remaining[0], 2))
            c.load(2, 1, 2, 1)
            c.check("!=", 2, 1, status("mut."+a.name, 4))
            c.load(4, FP, c.pid)
            c.compare_keys((1, 40), (4, 0), c.error(status("owner."+a.name, 9)))
            c.load(2, 1, 80)
            c.check("!=", 2, a.size, status("size."+a.name, 6))
        c.store(FP, a.slot, 1)
        c.cached_key = None
        c.tail_used = True
        return
    check(
        len(c.loops) == 1 and not c.tail_used and not c.blocks,
        "group loop must execute exactly once at top level",
    )
    c.tail_used = True
    c.in_group = True
    c.load(1, FP, c.cursor)
    for a in c.p.group.values():
        c.store(FP, a.slot, 1)
        advance(c)
    c.store(FP, c.cursor, 1)
    for _, name, seeds in c.p.pdas:
        if name in c.p.group:
            check(
                isinstance(seeds[0], ast.Call) and ast.unparse(seeds[0].func) == "program_id",
                "group PDA must use external program",
            )
            c.derive(name, seeds)
    if c.reg_input:
        c.load(0, FP, c.in_data)
