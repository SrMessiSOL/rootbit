"""Local little-endian reconstruction from declared account bytes."""
import ast


def field(c, expr):
    # Recognize the complete initializer, never a subexpression of a
    # different sum. A checked u16/u32 expands into a left-associated tree.
    terms = []
    while isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        if len(terms) == 3:
            return None
        terms.append(expr.right)
        expr = expr.left
    terms.append(expr)
    if len(terms) not in (2, 4):
        return None
    account = None
    for i, term in enumerate(reversed(terms)):
        if not (isinstance(term, ast.BinOp) and isinstance(term.op, ast.Mult)
                and isinstance(term.right, ast.Constant) and type(term.right.value) is int
                and term.right.value == 1 << (8*i) and isinstance(term.left, ast.Attribute)
                and isinstance(term.left.value, ast.Name)):
            return None
        role, pos, kind = c.field(term.left)
        if kind != "u8" or term.left.attr not in role.fields:
            return None
        if account is None:
            account, offset = role, pos
            if (role.alias or role.target or role.interface or role.pinned
                    or "owned" not in role.flags or role.flags - {"owned", "mut", "signer", "prefix"}
                    or (role.name not in c.p.accounts and role.name not in c.p.group)):
                return None
            size = role.size if role.size is not None else role.minimum
            if offset < 88 or offset + len(terms) > 88 + size:
                return None
        elif role is not account or pos != offset + i:
            return None
    # All inputs are u8. The largest partial sum fits u32, so the
    # checked multiplications and additions cannot report overflow.
    return account, offset, len(terms)
