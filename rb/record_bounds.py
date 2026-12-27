"""Local immutable expressions of the form constant + stride * loop_index."""
import ast
from typing import NamedTuple
from .language import MAX_ACCOUNT_DATA


class Access(NamedTuple):
    loop: int
    name: str
    count: int
    stride: int
    offset: int
    guard: int | None
    origin: str = "loop"


def exact_length(body, i):
    """Only an adjacent let/data_len and unconditional success edge."""
    if not i:
        return
    prev, row = body[i-1][1], body[i][1]
    if row[0] != "require" or len(row) not in (2, 4) or prev[0] != "let":
        return
    expr, test = prev[-1], row[1]
    if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
            and expr.func.id == "data_len" and len(expr.args) == 1
            and isinstance(expr.args[0], ast.Name) and isinstance(test, ast.Compare)
            and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)
            and isinstance(test.left, ast.Name) and test.left.id == prev[1]
            and isinstance(test.comparators[0], ast.Constant)
            and type(test.comparators[0].value) is int
            and 0 < test.comparators[0].value <= MAX_ACCOUNT_DATA):
        return expr.args[0].id, test.comparators[0].value


def affine(node, known):
    if isinstance(node, ast.Name):
        return known.get(node.id)
    if isinstance(node, ast.Constant) and type(node.value) is int and 0 <= node.value < 2**64:
        return 0, node.value
    if not isinstance(node, ast.BinOp):
        return None
    a, b = affine(node.left, known), affine(node.right, known)
    if a is None or b is None:
        return None
    if isinstance(node.op, ast.Add):
        return a[0]+b[0], a[1]+b[1]
    if isinstance(node.op, ast.Mult) and not (a[0] and b[0]):
        return a[0]*b[1]+a[1]*b[0], a[1]*b[1]


def plan(program):
    # Only positive, monotonic arithmetic over a single induction variable.
    # Never import facts from mutable values, a different iteration or a join.
    uses, scopes, loop, known = {}, [], None, {}
    widths = {"load8": 1, "load16": 2, "load32": 4, "load64": 8}
    lengths = {}
    fixed = not any(w[0] in ("invoke", "create_pda", "close_pda", "__rbi_close_owned", "close")
                    for _, w in program.body)
    for pos, (_, row) in enumerate(program.body):
        head = row[0]
        if not scopes and fixed and head == "require":
            guard = exact_length(program.body, pos)
            if guard:
                lengths[guard[0]] = (guard[1], pos)
        if head in ("for", "while", "if"):
            scopes.append((loop, known))
            if head != "if":
                loop, known = None, {}
                if head == "for" and len(row) == 7 and row[-1].isascii() and row[-1].isdigit():
                    count = int(row[-1])
                    if 1 < count <= 65535:
                        loop, known = (pos, row[1], count), {row[1]: (1, 0)}
            else:
                known = known.copy()
        elif head == "else" and scopes:
            known = scopes[-1][1].copy()
        elif head in ("done", "end") and scopes:
            loop, known = scopes.pop()
        elif loop:
            if head == "let" and len(row) == 4 and isinstance(row[3], ast.AST):
                expr = row[3]
                value = affine(expr, known)
                if value and max(value) < 2**64 and value[0]*(loop[2]-1)+value[1] < 2**64:
                    known[row[1]] = value
                if not (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                        and expr.func.id in widths and len(expr.args) == 2
                        and all(isinstance(a, ast.Name) for a in expr.args)):
                    continue
                base, index = [a.id for a in expr.args]
                width = widths[expr.func.id]
            elif head == "__rbi_lookup" and row[4] == "offset":
                base, index, width = row[3], row[5], 32
            else:
                continue
            account = program.accounts.get(base)
            if (not account or account.alias or account.flags - {"owned", "mut", "signer", "prefix"}
                    or index not in known):
                continue
            extent = account.size if account.size is not None else account.minimum
            stride, offset = known[index]
            gate = None
            if "prefix" in account.flags and base in lengths and lengths[base][0] > extent:
                extent, gate = lengths[base]
            # The index product is in a register. A key comparison still
            # emits four immediate word displacements from the same base.
            if (0 < stride and offset + (loop[2]-1)*stride + width <= extent
                    and (width != 32 or 88 + offset + 24 <= 32767)):
                uses[pos] = Access(*loop, stride, offset, gate)
    return uses


def emit(c, access, account):
    """The caller evaluates the checked temporaries in source order."""
    from .language import check

    index, mutable = c.locals[access.name]
    if access.origin == "loop":
        check(not mutable and c.loops and c.loops[-1][1] == index, "lost induction index")
    else:
        check(mutable == (access.origin == "guard"), "lost selection witness")
    c.load(4, 10, index)
    if access.stride != 1:
        c.alu("*", 4, access.stride)
    c.alu("+", 4, c.base(account), reg=True)
    return 88 + access.offset
