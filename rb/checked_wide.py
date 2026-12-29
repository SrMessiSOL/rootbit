"""Recognize complete checked widening/narrowing sequences in the physical IR.

Templates are deliberately independent of numeric.lower. A change to the
lowering must fail closed until its evaluation order and checks are reviewed.
"""
import ast
from functools import lru_cache
import re

from . import opt
from .language import ident


# The entire base-2**32 product of two one-word inputs, including both
# cross terms. Variables other than X, Y and D are bound exactly once.
PRODUCT = """
let p = (X % B) * (Y % B)
let u = (X / B) * (Y % B) + p / B
let v = (Y / B) * (X % B) + u % B
let lo = (v % B) * B + p % B
let hi = (X / B) * (Y / B) + u / B + v / B + X * 0 + Y * 0
"""
STRICT = """
var a = 0
var b = hi - 0
if lo < 1
a = M - (1 - lo) + 1
b = b - 1
else
a = lo - 1
end
"""
UP = """
var t = 0
var s = 0 - 0
if D < 1
t = M - (1 - D) + 1
s = s - 1
else
t = D - 1
end
var a = 0
var b = hi + s
if lo > M - t
a = lo - (M - t) - 1
b = b + 1
else
a = lo + t
end
"""
DIVIDE = """
require D | 0 != 0
let q = __rb17quot({low}, {high}, D, 0)
let top = {high} / D
require top == 0
"""
REMAINDER = """
require D | 0 != 0
let q = __rb17remlo(X, 0, D, 0)
"""
SEQUENCES = {
    "muldiv": PRODUCT + DIVIDE.format(low="lo", high="hi"),
    "muldiv_up": PRODUCT + UP + DIVIDE.format(low="a", high="b"),
    "muldiv_strict": PRODUCT + STRICT + DIVIDE.format(low="a", high="b"),
    "product": PRODUCT,
    "bound_quotient": DIVIDE.format(low="X", high="Y"),
    "named_ratio": PRODUCT + "let a = lo\nlet b = hi\n" + DIVIDE.format(low="a", high="b"),
    "multiply": PRODUCT + "require hi == 0",
    "divide": DIVIDE.format(low="X", high="0"),
    "remainder": REMAINDER,
}


@lru_cache(maxsize=None)
def pattern(mode):
    rows = []
    for line in SEQUENCES[mode].strip().splitlines():
        if not line:
            continue
        if line in ("else", "end"):
            rows.append([line])
            continue
        lhs, rhs = line.split(" = ") if " = " in line else line.split(" ", 1)
        head = lhs.split()
        check = head == ["require"]
        if head[0] not in ("if", "require"):
            head.append("=")
        rows.append([*head, ast.parse(rhs, mode="eval").body, *(["else", "11"] if check else [])])
    return rows


def matches(expected, actual, env, zeros=()):
    # Only the product template opts in. Its two literal zeroes are
    # the high limbs in X * 0 and Y * 0, never the base or a divisor.
    if (zeros and isinstance(expected, ast.Constant) and expected.value == 0
            and isinstance(actual, ast.Name) and actual.id in zeros):
        return True
    if isinstance(expected, ast.Name):
        key = expected.id
        if key in ("X", "Y", "D"):
            if not (isinstance(actual, ast.Name)
                    or isinstance(actual, ast.Attribute) and isinstance(actual.value, ast.Name)
                    or isinstance(actual, ast.Constant) and type(actual.value) is int
                    and 0 <= actual.value <= opt.MAX):
                return False
            return ast.dump(env.setdefault(key, actual)) == ast.dump(actual)
        if key in ("B", "M"):
            return (isinstance(actual, ast.Constant) and type(actual.value) is int
                    and actual.value == (1 << 32 if key == "B" else opt.MAX))
        return isinstance(actual, ast.Name) and actual.id == env.get(key, key)
    if type(expected) is not type(actual):
        return False
    if isinstance(expected, ast.AST):
        return all(matches(getattr(expected, k), getattr(actual, k), env, zeros)
                   for k in expected._fields)
    if isinstance(expected, list):
        return len(expected) == len(actual) and all(matches(x, y, env, zeros) for x, y in zip(expected, actual))
    return expected == actual


def extents(body):
    """Also account for raw assignment destinations and loop bounds."""
    uses = {}
    for i, (_, row) in enumerate(body):
        for item in row:
            if isinstance(item, ast.AST):
                names = (n.id for n in ast.walk(item) if isinstance(n, ast.Name))
            else:
                names = re.findall(r"\w+", item)
            for name in names:
                uses.setdefault(name, [i, i])[1] = i
    return uses


class ProductWord(ast.expr):
    """Compiler-private limb projection. There is no unchecked source operator."""
    _fields = ("left", "right", "high")


def product_value(c, node):
    product = ast.BinOp(node.left, ast.Mult(), node.right)
    if c.intervals is not None and c.intervals.safe(product):
        return ast.Constant(0) if node.high else product
    return node


def high_product(c):
    """For r3=x, r2=y, compute the high word with one saved register."""
    frame = c.frame
    slot = c.reserve(8)
    full, exact, done = c.label(), c.label(), c.label()
    c.const(5, 1 << 32)
    c.mov(1, 2)
    c.mov(4, 3)
    c.alu("/", 2, 5, reg=True)
    c.alu("/", 3, 5, reg=True)
    c.branch("!=", 2, 0, full)
    c.branch("==", 3, 0, done)  # Both upper halves zero, r2 already zero.
    c.mark(full)
    c.alu("%", 1, 5, reg=True)
    c.alu("%", 4, 5, reg=True)
    # x=aB+b, y=cB+d. Now r1=d, r2=c, r3=a and r4=b.
    c.store(10, slot, 6)
    c.mov(6, 1)
    c.alu("*", 6, 4, reg=True)
    c.alu("/", 6, 5, reg=True)
    c.alu("*", 1, 3, reg=True)
    c.alu("+", 1, 6, reg=True)  # u = ad + floor(bd/B)
    c.alu("*", 4, 2, reg=True)  # v = bc
    c.alu("*", 2, 3, reg=True)
    c.alu("+", 4, 1, reg=True)
    c.branch(">=", 4, 1, exact, reg=True)
    c.alu("+", 2, 5, reg=True)  # carry B**2 divided by B
    c.mark(exact)
    c.alu("/", 4, 5, reg=True)
    c.alu("+", 2, 4, reg=True)
    c.load(6, 10, slot)
    c.mark(done)
    c.frame = frame


def bounded_high_product(c, node):
    """Compute the high word when at least one loaded factor fits 32 bits."""
    if (c.field_facts is None or c.intervals is None or c.native_env is not None
            or c.fixed or c.pinned or c.free):
        return False
    # Both factors have already been evaluated in source order. Use only
    # the current checked ranges, never a value observed in a prior load.
    base = 1 << 32
    for factor, x, y in ((node.right, 3, 2), (node.left, 2, 3)):
        bound = c.field_facts.bounds(factor, c.intervals.ranges)
        if bound is not None and 0 <= bound[0] <= bound[1] < base:
            break
    else:
        return False
    # x = a*B + b. With y < B, a*y + floor(b*y/B) <=
    # (B-1)^2 + B-2 < B^2. The discarded fraction cannot carry
    # across another division by B. No spill or wrapping addition.
    c.const(4, base)
    c.mov(5, x)
    c.alu("%", 5, 4, reg=True)
    c.alu("/", x, 4, reg=True)
    c.alu("*", 5, y, reg=True)
    c.alu("*", 2, 3, reg=True)
    if c.wide_ratio:
        # Keep the short path for small operands. If a*y = 0 the
        # high word is necessarily zero and is already in r2.
        done = c.label()
        c.branch("==", 2, 0, done)
    c.alu("/", 5, 4, reg=True)
    c.alu("+", 2, 5, reg=True)
    c.alu("/", 2, 4, reg=True)
    if c.wide_ratio:
        c.mark(done)
    return True


def emit_product(c, node):
    # Only literal, local, input or account words can occur here. No
    # assignment or other effects separate the two limb projections.
    c.value(node.left)
    c.mov(3, 2)
    c.value(node.right)
    if not node.high:
        c.alu("*", 2, 3, reg=True)
        return
    if bounded_high_product(c, node):
        return
    # Only the top-level checked binding has r1 available. A residue
    # calculation may call emit_product with live intermediate values.
    if (c.wide_ratio and c.intervals is not None and not c.fixed and not c.pinned
            and not c.p.group and c.native_env is None and not c.free
            and c.p.body[c.body_index][1][0] == "let" and c.p.body[c.body_index][1][-1] is node):
        high_product(c)
        return
    # With B=2**32, x = a*B+b, y = c*B+d.
    # u = a*d + floor(b*d/B), v = b*c + (u % B).
    # Both are at most (B-1)**2 + B-1. The high word is exactly
    # a*c + floor(u/B) + floor(v/B), bounded by 2**64-2.
    frame = c.frame
    saves = [(reg, c.reserve(8)) for reg in (6, 7)]
    for reg, slot in saves:
        c.store(10, slot, reg)
    c.const(4, 1 << 32)
    c.mov(5, 2)
    c.mov(6, 3)
    for lo, hi in ((5, 2), (6, 3)):
        c.alu("%", lo, 4, reg=True)
        c.alu("/", hi, 4, reg=True)
    c.mov(7, 5)
    c.alu("*", 7, 6, reg=True)
    c.alu("/", 7, 4, reg=True)
    c.alu("*", 6, 2, reg=True)
    c.alu("+", 6, 7, reg=True)
    c.alu("*", 5, 3, reg=True)
    c.mov(7, 6)
    c.alu("%", 7, 4, reg=True)
    c.alu("+", 5, 7, reg=True)
    c.alu("*", 2, 3, reg=True)
    for cross in (5, 6):
        c.alu("/", cross, 4, reg=True)
        c.alu("+", 2, cross, reg=True)
    for reg, slot in saves:
        c.load(reg, 10, slot)
    c.frame = frame


def match(program, start, mode, uses, zeros=()):
    rows = pattern(mode)
    stop = start + len(rows)
    target = "muldiv" if mode == "named_ratio" else mode
    if stop >= len(program.body) or (target.startswith("muldiv") and target in program.functions):
        return None
    env, temps = {}, set()
    for i, expected in enumerate(rows, start):
        row = program.body[i][1]
        if len(expected) != len(row):
            return None
        if expected[0] in ("let", "var"):
            key, name = expected[1], row[1]
            if (not isinstance(name, str) or not name.startswith("__rbi_")
                    or name in program.names or name in temps or name not in uses or uses[name][0] != i):
                return None
            ident(name)
            temps.add(name)
            env[key] = name
        for x, y in zip(expected, row):
            if isinstance(x, str):
                if env.get(x, x) != y:
                    return None
            elif not matches(x, y, env, zeros if mode == "product" else ()):
                return None
    result = env["lo" if mode in ("multiply", "product") else "q"]
    kept = {result, env["hi"]} if mode == "product" else {result}
    if any(uses[name][1] >= stop for name in temps - kept):
        return None
    args = [env[k] for k in ("X", "Y", "D") if k in env]
    if any(n.id in temps for arg in args for n in ast.walk(arg) if isinstance(n, ast.Name)):
        return None
    if mode == "product":
        return stop, [["let", env[key], "=", ProductWord(left=args[0], right=args[1], high=high)]
                      for key, high in (("lo", False), ("hi", True))]
    if mode == "bound_quotient":
        # H*2**64 + L divided by D fits iff H < D. This also rejects D=0.
        guard = ast.Compare(env["Y"], [ast.Lt()], [env["D"]])
        return stop, [["require", guard, "else", "11"], program.body[start + 1][1]]
    ops = {"multiply": ast.Mult, "divide": ast.Div, "remainder": ast.Mod}
    if mode in ops:
        expr = ast.BinOp(args[0], ops[mode](), args[1])
    else:
        expr = ast.Call(ast.Name(target, ast.Load()), args, [])
    return stop, [["let", result, "=", expr]]


def specialize(program, protected, *, word_proofs=False):
    """Keep every original index for write tracing and source diagnostics."""
    from .typed_ranges import direct_guard, narrow_guard
    body = program.body
    uses = None
    skip = set()
    zeros, scopes = frozenset(), []
    for i, (line, row) in enumerate(program.body):
        if i in skip:
            continue
        if word_proofs:
            if row[0] in ("if", "for", "while", "__rbi_lookup"):
                scopes.append(zeros)
            elif row[0] == "else":
                zeros = scopes[-1] if scopes else frozenset()
            elif row[0] in ("end", "done", "__rbi_endlookup"):
                zeros = scopes.pop() if scopes else frozenset()
        if line in protected:
            continue
        if (row[0] == "let" and isinstance(row[-1], ast.BinOp) and isinstance(row[-1].op, ast.Mult)
                and isinstance(row[-1].left, ast.BinOp) and isinstance(row[-1].left.op, ast.Mod)):
            modes = ("multiply", "muldiv", "muldiv_up", "muldiv_strict", "named_ratio", "product")
        elif (row[0] == "require" and len(row) > 1 and isinstance(row[1], ast.Compare)
              and isinstance(row[1].left, ast.BinOp) and isinstance(row[1].left.op, ast.BitOr)):
            modes = ("divide", "remainder", "bound_quotient")
        elif row[0] == "var" and i + 8 < len(body):
            if uses is None:
                uses = extents(body)
            wide = narrow_guard(program, i + 15, uses) if word_proofs and i + 15 < len(body) else None
            end = i + (15 if wide else 8)
            direct = wide or direct_guard(program, end, uses)
            if direct is None or any(n in protected for n, _ in body[i:end+1]):
                continue
            if wide:
                zeros = zeros | {wide[1].left.id}
            if body is program.body:
                body = list(body)
            for j in range(i, end):
                body[j] = (body[j][0], [""])
                skip.add(j)
            body[end] = (body[end][0], direct)
            continue
        else:
            continue
        if uses is None:
            uses = extents(body)
        for mode in modes:
            found = match(program, i, mode, uses, zeros)
            if found is None:
                continue
            stop, replacement = found
            if any(n in protected for n, _ in body[i:stop]):
                continue
            if body is program.body:
                body = list(body)
            for j, words in enumerate(replacement, i):
                body[j] = (body[j][0], words)
            for j in range(i + len(replacement), stop):
                body[j] = (body[j][0], [""])
                skip.add(j)
            break
    return body, skip


def inline_ratio(c, node):
    """Prefer a word expression when the exact product fits on this path."""
    if c.intervals is None or node.func.id not in ("muldiv", "muldiv_up", "muldiv_strict"):
        return None
    if not all(isinstance(a, (ast.Constant, ast.Name)) for a in node.args):
        return None
    x, y, d = node.args
    product = ast.BinOp(x, ast.Mult(), y)
    bounds = opt.bounds(product, c.intervals.ranges)
    if bounds is None:
        return None
    if node.func.id == "muldiv_up":
        divisor = opt.bounds(d, c.intervals.ranges)
        if divisor is None or divisor[0] < 1 or bounds[1] + divisor[1] - 1 > opt.MAX:
            return None
        product = ast.BinOp(product, ast.Add(), ast.BinOp(d, ast.Sub(), ast.Constant(1)))
    elif node.func.id == "muldiv_strict":
        product = ast.BinOp(product, ast.Sub(), ast.Constant(1))
    return ast.BinOp(product, ast.Div(), d)


def scalar_arguments(c, node):
    """Only leaves loaded independently from the frame, input or a literal."""
    if (c.intervals is None or c.fixed or c.pinned or c.p.group
            or c.native_env is not None or not hasattr(c, "body_index")):
        return False
    row = c.p.body[c.body_index][1]
    if row[0] != "let" or row[-1] is not node:
        return False
    for arg in node.args:
        if isinstance(arg, ast.Constant) and type(arg.value) is int and 0 <= arg.value <= opt.MAX:
            continue
        if not isinstance(arg, ast.Name):
            return False
        if arg.id not in c.locals and not (c.reg_input and arg.id in c.p.inputs
                                           and c.p.inputs[arg.id][1] in ("u8", "u64")):
            return False
    return True


def stage_word(c, arg, reg):
    """Keep normal expression validation and change only the leaf destination."""
    from .language import check

    pc = len(c.insns)
    c.value(arg, depth=1)
    op, dst, src, off, imm, text = c.insns[pc]
    check(dst == 2 and ((op in (0x71, 0x79, 0xb7) and src in (0, 10) and len(c.insns) == pc+1)
                        or (op == 0x18 and len(c.insns) == pc+2 and c.insns[pc+1][0] == 0)),
          "unexpected ratio argument load")
    c.insns[pc] = (op, reg, src, off, imm, text.replace(" r2,", f" r{reg},"))


def split_ratio(c, node):
    """For x = q*d + r and y <= d, only r*y needs rounding."""
    x, y, d = node.args
    if node.func.id not in ("muldiv", "muldiv_up") or not isinstance(d, ast.Constant):
        return False
    divisor = d.value
    if not 0 < divisor < 1 << 31:
        return False
    # Nonnegative y <= d implies q*y <= x and ceil(r*y/d) <= r.
    # Even r*y + d - 1 is strictly below d*d, so no limb wraps.
    for factor, source in ((y, x), (x, y)):
        bounds = opt.bounds(factor, c.intervals.ranges)
        if bounds and bounds[1] <= divisor:
            break
    else:
        return False
    stage_word(c, source, 2)
    stage_word(c, factor, 3)
    c.mov(4, 2)
    c.alu("/", 2, divisor)
    c.alu("%", 4, divisor)
    c.alu("*", 2, 3, reg=True)
    c.alu("*", 4, 3, reg=True)
    if node.func.id == "muldiv_up":
        c.alu("+", 4, divisor-1)
    c.alu("/", 4, divisor)
    c.alu("+", 2, 4, reg=True)
    return True
