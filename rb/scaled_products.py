"""Inductive bounds for unsigned, floor-rounded fixed precision products."""
import ast
from math import isqrt

from . import opt
from .checked_wide import stage_word


def scale_of(node):
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "muldiv" and len(node.args) == 3 and not node.keywords
            and all(isinstance(a, ast.Name) for a in node.args[:2])
            and isinstance(node.args[2], ast.Constant)):
        s = node.args[2].value
        if type(s) is int and 0 < s < 2**31:
            return s
        if type(s) is int and 0 < s < 2**62 and isqrt(s)**2 == s:
            return s


def seeds(c):
    # Only declarations on the entering straight-line path. Stop at any
    # branch, assignment, previous loop, call statement or other effect.
    pos = c.body_index
    while pos and c.p.body[pos-1][1][0] in ("let", "var", "require", ""):
        pos -= 1
    initial = {}
    for _, row in c.p.body[pos:c.body_index]:
        if row[0] == "var" and len(row) == 4:
            name = row[1]
            bound = opt.bounds(row[-1], c.intervals.ranges)
            if bound and name in c.locals and c.locals[name][1]:
                initial[name] = bound[1]
    return initial


def sites(c):
    """Every update must preserve the same interval, even on skipped branches."""
    if c.loops or c.intervals is None or c.p.group or c.outlining or "muldiv" in c.p.functions:
        return {}
    body = c.p.body
    products, updates, aliases = {}, [], {}
    for i in range(c.body_index+1, len(body)):
        row = body[i][1]
        head = row[0]
        if head == "done":
            break
        if not head:
            continue
        if head == "let" and len(row) == 4:
            expr = row[-1]
            scale = scale_of(expr)
            if scale:
                products[i] = (scale, {a.id for a in expr.args[:2]})
                aliases[row[1]] = i
            elif isinstance(expr, ast.Name) and expr.id in aliases:
                aliases[row[1]] = aliases[expr.id]
            else:
                aliases.pop(row[1], None)
        elif head in ("if", "else", "end", "break", "require"):
            aliases.clear()
        elif len(row) == 3 and row[1] == "=" and isinstance(head, str) and head.isidentifier():
            rhs = row[2]
            updates.append((head, aliases.get(rhs.id) if isinstance(rhs, ast.Name) else None))
            aliases.clear()
        else:
            return {}
    if not products:
        return {}
    initial = seeds(c)
    result = {}
    for scale in {s for s, _ in products.values()}:
        # Greatest subset closed under *all* its updates. A product of
        # members of [0,S], divided by S, remains in [0,S].
        live = {name for name, top in initial.items() if top <= scale}
        while live:
            valid = {i for i, (s, args) in products.items() if s == scale and args <= live}
            invalid = {name for name, source in updates if source not in valid}
            if not live.intersection(invalid):
                result.update(dict.fromkeys(valid, scale))
                break
            live -= invalid
    return result


def emit(c, node, scale):
    """At a checked word let, r1..r5 are scratch. Keep the input base in r0."""
    x, y, _ = node.args
    stage_word(c, x, 2)
    square = x.id == y.id
    if not square:
        stage_word(c, y, 3)
    if scale < 2**31:
        c.alu("*", 2, 2 if square else 3, reg=True)
        if scale != 1:
            c.alu("/", 2, scale)
        return
    # x=hB+l, y=kB+m. Only the low product needs an inner floor.
    # h,k <= B, l,m < B. The cross sum is below 2*B**2+B < 2**64.
    b = isqrt(scale)
    c.mov(4, 2)
    c.alu("%", 4, b)
    c.alu("/", 2, b)
    if square:
        c.mov(3, 4)
        c.alu("*", 3, 3, reg=True)
        c.alu("/", 3, b)
        c.alu("*", 4, 2, reg=True)
        c.alu("+", 4, 4, reg=True)
        c.alu("+", 4, 3, reg=True)
        c.alu("*", 2, 2, reg=True)
    else:
        c.mov(5, 3)
        c.alu("%", 5, b)
        c.alu("/", 3, b)
        c.mov(1, 4)
        c.alu("*", 1, 5, reg=True)
        c.alu("/", 1, b)
        c.alu("*", 4, 3, reg=True)
        c.alu("*", 5, 2, reg=True)
        c.alu("+", 4, 1, reg=True)
        c.alu("+", 4, 5, reg=True)
        c.alu("*", 2, 3, reg=True)
    c.alu("/", 4, b)
    c.alu("+", 2, 4, reg=True)
