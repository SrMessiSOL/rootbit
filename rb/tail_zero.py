"""Recognize a bounded loop whose sole effect is clearing contiguous words."""
import ast

from .language import ident
from .sbpf import MEMSET


def window(c, start):
    body = c.p.body
    loop = body[start][1]
    if (c.loops or c.selection or c.p.group or c.modern or c.fixed or c.slot_reuse
            or c.pinned or c.outlining or not c.reg_input or start+3 >= len(body)
            or len(loop) != 7 or loop[2:6] != ["in", "0", ".", "."]
            or not (loop[6].isascii() and loop[6].isdigit() and 3 <= int(loop[6]) <= 65535)):
        return None
    scale = body[start+1][1]
    if (len(scale) != 4 or scale[0] != "let" or scale[2] != "="
            or not isinstance(scale[3], ast.BinOp) or not isinstance(scale[3].op, ast.Mult)
            or not isinstance(scale[3].left, ast.Name) or scale[3].left.id != loop[1]
            or not isinstance(scale[3].right, ast.Constant) or scale[3].right.value != 8):
        return None
    store = start+2
    names = [loop[1], scale[1]]
    offset = ast.Constant(0)
    add = body[store][1]
    if add[0] == "let":
        if (len(add) != 4 or add[2] != "=" or store+2 >= len(body)
                or not isinstance(add[3], ast.BinOp) or not isinstance(add[3].op, ast.Add)
                or not isinstance(add[3].right, ast.Name) or add[3].right.id != scale[1]
                or not isinstance(add[3].left, ast.Name)):
            return None
        offset = add[3].left
        if offset.id not in c.locals and c.p.inputs.get(offset.id, (0, None))[1] not in ("u8", "u64"):
            return None
        names.append(add[1])
        store += 1
    if (len(set(names)) != len(names) or any(not name.startswith("__rbi_") or ident(name) in c.p.names
                                             for name in names)):
        return None
    row = body[store][1]
    if (len(row) != 11 or row[:4] != ["__rbi_store64", "(", "tail", "("]
            or row[5:10] != [")", ",", names[-1], ")", "="]
            or not isinstance(row[-1], ast.Constant) or type(row[-1].value) is not int or row[-1].value
            or body[store+1][1] != ["done"]):
        return None
    role = c.p.accounts.get(row[4])
    if (role is None or role.alias or not {"mut", "owned", "prefix"} <= role.flags
            or role.flags - {"mut", "owned", "prefix", "signer"}
            or not 0 < role.minimum <= 32767-88):
        return None
    return store, (role, offset, int(loop[-1]))


def emit(c, role, offset, words):
    span = 8 * words
    limit = role.minimum + span
    c.value(offset)
    reg = c.base(role)
    c.load(3, reg, 80)
    c.check("<", 3, limit, 13)
    c.alu("-", 3, limit)
    c.check(">", 2, 3, 13, reg=True)
    first = 88 + role.minimum
    if words <= 16 and first + span - 8 <= 32767:
        c.mov(4, reg)
        c.alu("+", 4, 2, reg=True)
        c.const(2, 0)
        for i in range(words):
            c.store(4, first + 8 * i, 2)
    else:
        c.mov(1, reg)
        c.alu("+", 1, 2, reg=True)
        c.alu("+", 1, first)
        c.const(2, 0)
        c.const(3, span)
        c.syscall(MEMSET)
        c.load(0, 10, c.in_data)
