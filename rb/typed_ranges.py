"""Path-local facts for the checked word IR. No facts about mutable storage."""
import ast
from . import opt

WORD = (0, opt.MAX)
COMPARE = {ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b,
           ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b,
           ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b}
INVERSE = {ast.Lt: ast.GtE, ast.GtE: ast.Lt, ast.Gt: ast.LtE, ast.LtE: ast.Gt,
           ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}
SWAP = {ast.Lt: ast.Gt, ast.Gt: ast.Lt, ast.LtE: ast.GtE, ast.GtE: ast.LtE,
        ast.Eq: ast.Eq, ast.NotEq: ast.NotEq}
ORDER = {(0,): ast.Lt, (0, 1): ast.LtE, (2,): ast.Gt, (1, 2): ast.GtE,
         (1,): ast.Eq, (0, 2): ast.NotEq}


def comparison(node):
    return (isinstance(node, ast.Compare) and len(node.ops) == len(node.comparators) == 1
            and type(node.ops[0]) in COMPARE)


def literal(node):
    return isinstance(node, ast.Constant) and type(node.value) is int and 0 <= node.value <= opt.MAX


def ordered_guard(body, i, test):
    """Recognize a complete unsigned three-way comparison in older typed IR.

    The output flag must be fresh and contain exactly 0, 1 or 2. Never
    approximate a multiword or signed comparison from its final fragment.
    Only use the meaning on the successful edge of the *existing* guard.
    """
    if i < 8 or not isinstance(test.left, ast.Name) or not literal(test.comparators[0]):
        return None
    rows = [row for _, row in body[i-8:i]]
    flag = test.left.id
    for ix, prefix, value in ((0, ["var", flag, "="], 1), (2, [flag, "="], 0), (5, [flag, "="], 2)):
        row = rows[ix]
        if row[:-1] != prefix or not literal(row[-1]) or row[-1].value != value:
            return None
    if rows[3] != ["else"] or rows[6:] != [["end"], ["end"]]:
        return None
    if any(r[:-1] != ["if"] or not comparison(r[-1]) for r in (rows[1], rows[4])):
        return None
    a, b = rows[1][1], rows[4][1]
    if not (isinstance(a.ops[0], ast.Lt) and isinstance(b.ops[0], ast.Gt)
            and ast.dump(a.left) == ast.dump(b.left)
            and ast.dump(a.comparators[0]) == ast.dump(b.comparators[0])):
        return None
    allowed = tuple(n for n in range(3) if COMPARE[type(test.ops[0])](n, test.comparators[0].value))
    if allowed in ORDER:
        return ast.Compare(a.left, [ORDER[allowed]()], a.comparators)
    return None


class Facts:
    def __init__(self, program):
        # The input decoder physically loads u8s and u64s. A typed
        # destination alone never justifies a narrowing conversion.
        self.ranges = {name: (0, 255) if kind == "u8" else WORD
                       for name, (_, kind) in program.inputs.items() if kind in ("u8", "u64")}
        self.values = {}
        self.scopes = []

    def enter(self, test=None):
        self.scopes.append((self.ranges.copy(), self.values.copy(), test))
        if test is not None:
            self.refine(test)

    def otherwise(self):
        facts, values, test = self.scopes[-1]
        self.ranges, self.values = facts.copy(), values.copy()
        if comparison(test):
            self.refine(ast.Compare(test.left, [INVERSE[type(test.ops[0])]()], test.comparators))

    def leave(self):
        self.ranges, self.values, _ = self.scopes.pop()

    def refine(self, test):
        if not comparison(test):
            return
        a, b, op = test.left, test.comparators[0], type(test.ops[0])
        if literal(a):
            a, b, op = b, a, SWAP[op]
        # Narrow only immutable words after the comparison has executed.
        if not isinstance(a, ast.Name) or a.id not in self.ranges:
            return
        bounds = opt.bounds(b, self.ranges)
        if bounds is None:
            return
        x, y = bounds
        lo, hi = self.ranges[a.id]
        if op is ast.Lt:
            hi = min(hi, y - 1)
        elif op is ast.LtE:
            hi = min(hi, y)
        elif op is ast.Gt:
            lo = max(lo, x + 1)
        elif op is ast.GtE:
            lo = max(lo, x)
        elif op is ast.Eq:
            lo, hi = max(lo, x), min(hi, y)
        elif x == y:
            lo, hi = lo + int(lo == x), hi - int(hi == x)
        if lo <= hi:
            self.ranges[a.id] = lo, hi

    def learn(self, body, i, test):
        if comparison(test):
            self.refine(test)
            lowered = ordered_guard(body, i, test)
            if lowered is not None:
                self.refine(lowered)

    def bind(self, name, expr):
        self.ranges[name] = opt.bounds(expr, self.ranges) or WORD

    def pure_key(self, expr):
        # Share only already evaluated, total arithmetic on immutable
        # values. No fields, variable reads, pointers, calls or indices.
        if isinstance(expr, ast.BinOp) and opt.bounds(expr, self.ranges) is not None:
            return ast.dump(expr)
        return None
