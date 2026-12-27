"""Reuse a completed private quotient in a checked two-word binding."""
import ast

from .checked_wide import ProductWord, emit_product, matches, pattern


def immutable(c, arg):
    if isinstance(arg, ast.Constant):
        return type(arg.value) is int and 0 <= arg.value < 1 << 64
    if isinstance(arg, ast.Name):
        if arg.id in c.locals:
            return not c.locals[arg.id][1]
        return arg.id in c.p.inputs and c.p.inputs[arg.id][1] in ("u8", "u64")
    return False


def rounded(c):
    """Match the entire checked adjustment and guard feeding the low quotient."""
    pos = c.body_index
    for mode, correction in (("muldiv_up", 1), ("muldiv_strict", -1)):
        # Use the checked-wide lowering grammar without the initial product
        # or the final narrowing. An ordinary input pair supplies lo and hi.
        rows = pattern(mode)[len(pattern("product")):-2]
        start = pos+1-len(rows)
        if start < 0:
            continue
        actual = [row for _, row in c.p.body[start:pos+1]]
        # Both forms end in the same seven-row carry/borrow tree and
        # two-row division prefix. Restrict the source limbs to names.
        high, low = actual[-9][-1], actual[-8][-1]
        if not (isinstance(high, ast.BinOp) and isinstance(low, ast.Compare)
                and isinstance(high.left, ast.Name) and isinstance(low.left, ast.Name)
                and immutable(c, high.left) and immutable(c, low.left)):
            continue
        env = {"lo": low.left.id, "hi": high.left.id}
        for expected, row in zip(rows, actual):
            if len(expected) != len(row):
                break
            if expected[0] in ("let", "var"):
                name = row[1]
                if not isinstance(name, str) or not name.startswith("__rbi_"):
                    break
                env[expected[1]] = name
            if not all((env.get(x, x) == y if isinstance(x, str) else matches(x, y, env))
                       for x, y in zip(expected, row)):
                break
        else:
            if immutable(c, env["D"]):
                return ("rounded", env["lo"], env["hi"], ast.dump(env["D"])), correction


def residue(c, args, q, upper):
    """Take the low and high words of N - Q*D. Internal word operations wrap."""
    low, high, divisor, top = args
    if not upper:
        c.value(divisor)
        c.load(3, 10, c.locals[q][0])
        c.alu("*", 3, 2, reg=True)
        c.value(low)
        c.alu("-", 2, 3, reg=True)
        return
    # If D fits one word, the upper remainder is zero even for a wide Q.
    # Otherwise Q fits one word. Take the high product and the borrow
    # from the low product independently before the final subtraction.
    done, skip = c.label(), c.label()
    c.value(top)
    c.branch("==", 2, 0, done)
    c.load(3, 10, c.locals[q][0])
    c.value(high)
    c.branch("==", 3, 0, done)
    emit_product(c, ProductWord(left=ast.Name(q, ast.Load()), right=divisor, high=True))
    c.mov(4, 2)
    c.load(3, 10, c.locals[q][0])
    c.value(top)
    c.alu("*", 2, 3, reg=True)
    c.alu("+", 4, 2, reg=True)
    c.value(divisor)
    c.alu("*", 3, 2, reg=True)
    c.value(low)
    c.branch(">=", 2, 3, skip, reg=True)
    c.alu("+", 4, 1)
    c.mark(skip)
    c.value(high)
    c.alu("-", 2, 4, reg=True)
    c.mark(done)


def reuse(c, node):
    # Only direct top-level lets enter here. Facts.values snapshots each
    # branch and loop, so the producer must dominate this use. Its private
    # slot must remain live and every operand must be immutable.
    if c.slot_reuse or c.free or c.modern:
        return False
    values = c.intervals.values
    result = c.p.body[c.body_index][1][1]
    if all(immutable(c, arg) for arg in node.args):
        key = ("quotient", *(ast.dump(a) for a in node.args))
        previous = values.get(key)
        if previous is not None:
            if node.func.id == "__rb17quot":
                c.load(2, 10, c.locals[previous][0])
            else:
                residue(c, node.args, previous, node.func.id == "__rb17remhi")
            return True
        if node.func.id == "__rb17quot":
            values[key] = result
    elif node.func.id == "__rb17quot":
        match = rounded(c)
        if match is not None:
            key, kind = match
            if key in values:
                name, prior = values[key]
                c.load(2, 10, c.locals[name][0])
                if prior != kind:
                    c.alu("+" if kind == 1 else "-", 2, 1)
                return True
            values[key] = result, kind
    return False
