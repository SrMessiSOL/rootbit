"""A bounded homogeneous sequence of records with heterogeneous permissions."""

import ast
from .language import Account, check, address, SPL
from .sbpf import FP
from .interfaces import advance


def declare(p, name, tail):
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


def begin(c):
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
