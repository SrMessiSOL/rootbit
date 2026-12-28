"""Path-local facts for the checked word IR. No facts about mutable storage."""
import ast
from . import opt
from .native_facts import NativeFacts, WORD, hull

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


def limb(rows, flag):
    """A greater or lesser limb overwrites the previous order. A tie preserves it."""
    if rows[2] != ["else"] or rows[5:] != [["end"], ["end"]]:
        return None
    for row, value in ((rows[1], 0), (rows[4], 2)):
        if row[:-1] != [flag, "="] or not literal(row[-1]) or row[-1].value != value:
            return None
    if any(r[:-1] != ["if"] or not comparison(r[-1]) for r in (rows[0], rows[3])):
        return None
    a, b = rows[0][1], rows[3][1]
    if not (isinstance(a.ops[0], ast.Lt) and isinstance(b.ops[0], ast.Gt)
            and ast.dump(a.left) == ast.dump(b.left)
            and ast.dump(a.comparators[0]) == ast.dump(b.comparators[0])):
        return None
    return a.left, a.comparators[0]


def ordered_guard(body, i, test, *, wide=False):
    """Require a fresh flag and the entire unsigned lowering, in limb order."""
    length = 15 if wide else 8
    if i < length or not isinstance(test.left, ast.Name) or not literal(test.comparators[0]):
        return None
    flag = test.left.id
    first = body[i-length][1]
    if first[:-1] != ["var", flag, "="] or not literal(first[-1]) or first[-1].value != 1:
        return None
    allowed = tuple(n for n in range(3) if COMPARE[type(test.ops[0])](n, test.comparators[0].value))
    if allowed not in ORDER:
        return None
    rows = [row for _, row in body[i-length+1:i]]
    low = limb(rows[:7], flag)
    if not low:
        return None
    if wide:
        high = limb(rows[7:], flag)
        return (low, high, ORDER[allowed]) if high else None
    return ast.Compare(low[0], [ORDER[allowed]()], [low[1]])


def narrow_guard(program, i, uses):
    """Keep the rejection point. A successful two-word guard proves hi == 0."""
    if i < 17:
        return None
    row = program.body[i][1]
    if not (row[0] == "require" and (len(row) == 2 or len(row) == 4 and row[2] == "else")
            and comparison(row[1])):
        return None
    pair = ordered_guard(program.body, i, row[1], wide=True)
    if not pair:
        return None
    (lo, limit), (hi, top), relation = pair
    flag = row[1].left.id
    if (relation is not ast.LtE or not literal(limit) or limit.value != opt.MAX
            or not literal(top) or top.value or not flag.startswith("__rbi_")
            or not flag.isidentifier() or flag in program.names or uses.get(flag) != [i-15, i]):
        return None
    for index, limb_node in ((i-17, lo), (i-16, hi)):
        if (not isinstance(limb_node, ast.Name) or limb_node.id == flag
                or program.body[index][1][:-1] != ["let", limb_node.id, "="]):
            return None
    return ["require", ast.Compare(hi, [ast.Eq()], [top]), *row[2:]]


def direct_guard(program, i, uses):
    """Retire a private word-order flag consumed by exactly one guard.

    ordered_guard validates the complete assignment tree and maps the
    flag's three possible values to the original word predicate. Dropping
    the second pair of loads is valid only for stable scalar operands.
    """
    row = program.body[i][1]
    if not ((len(row) == 2 and row[0] in ("if", "require"))
            or (len(row) == 4 and row[0] == "require" and row[2] == "else")):
        return None
    test = row[1]
    if not comparison(test):
        return None
    direct = ordered_guard(program.body, i, test)
    if direct is None:
        return None
    flag = test.left.id
    if (not flag.startswith("__rbi_") or not flag.isidentifier() or flag in program.names
            or uses.get(flag) != [i - 8, i]):
        return None
    for operand in (direct.left, direct.comparators[0]):
        if literal(operand):
            continue
        if not isinstance(operand, ast.Name) or operand.id == flag:
            return None
        if operand.id in program.inputs and program.inputs[operand.id][1] not in ("u8", "u64"):
            return None
    return [row[0], direct, *row[2:]]


def intersect(interval, op, other):
    """Conservative projection onto the left operand on the successful edge."""
    lo, hi = interval
    x, y = other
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
    return (lo, hi) if lo <= hi else interval


class Facts:
    def __init__(self, program):
        # The input decoder physically loads u8s and u64s. A typed
        # destination alone never justifies a narrowing conversion.
        self.ranges = {name: (0, 255) if kind == "u8" else WORD
                       for name, (_, kind) in program.inputs.items() if kind in ("u8", "u64")}
        self.values = {}
        self.native = NativeFacts(program)
        self.scopes = []

    def enter(self, test=None):
        self.scopes.append((self.ranges.copy(), self.values.copy(), test, None))
        if test is not None:
            self.refine(test)

    def loop_index(self, row):
        """Body facts for the immutable counter of a checked native loop."""
        # begin_loop checked the capacity and skipped zero iterations. At
        # each back edge the private index is incremented and compared with
        # the same immutable snapshot. No body fact is carried to the next
        # iteration or the exit. leave() restores the pre-loop scope.
        index, limit = row[1], int(row[-1])
        self.ranges[index] = (0, limit - 1)
        if len(row) == 9 and row[6] in self.ranges:
            bound = row[6]
            self.ranges[bound] = intersect(self.ranges[bound], ast.Eq, (1, limit))
            self.add_edge(bound, index)
            self.ranges["gt", bound, index] = True

    def otherwise(self):
        facts, values, test, _ = self.scopes[-1]
        self.scopes[-1] = facts, values, test, self.ranges
        self.ranges, self.values = facts.copy(), values.copy()
        if comparison(test):
            self.refine(ast.Compare(test.left, [INVERSE[type(test.ops[0])]()], test.comparators))

    def leave(self):
        other = self.ranges
        self.ranges, self.values, test, first = self.scopes.pop()
        if test is None or first is None:
            return
        # Only incoming immutable identifiers are in scope after a join.
        # Merge numeric facts by union and order edges by intersection.
        for name in tuple(self.ranges):
            if not isinstance(name, str):
                continue
            self.ranges[name] = hull(first[name], other[name])
            for right in first.get(("below", name), ()):
                edge = "ge", name, right
                if right in self.ranges and edge in other and edge not in self.ranges:
                    self.add_edge(name, right)

    def add_edge(self, left, right):
        edge = "ge", left, right
        if edge not in self.ranges:
            self.ranges[edge] = True
            key = "below", left
            self.ranges[key] = self.ranges.get(key, ()) + (right,)

    def proves(self, body, i, test):
        if not comparison(test):
            return False
        # The order flag may have other uses, so keep its materialization.
        lowered = ordered_guard(body, i, test)
        target = lowered if lowered is not None else test
        if opt.prove(target, self.ranges):
            return True
        left, right = target.left, target.comparators[0]
        op = type(target.ops[0])
        if (op is ast.NotEq and literal(right) and right.value == 0
                and isinstance(left, ast.BinOp) and isinstance(left.op, ast.BitOr)):
            # Checked division tests both limbs. A set bit survives OR,
            # but neither operand may carry an unproved arithmetic error.
            a = opt.bounds(left.left, self.ranges)
            b = opt.bounds(left.right, self.ranges)
            if a and b and (a[0] or b[0]):
                return True
        if op is ast.LtE:
            left, right = right, left
        return op in (ast.GtE, ast.LtE) and self.safe(ast.BinOp(left, ast.Sub(), right))

    def refine(self, test):
        if not comparison(test):
            return
        a, b, op = test.left, test.comparators[0], type(test.ops[0])
        for left, right, rel in ((a, b, op), (b, a, SWAP[op])):
            if not isinstance(left, ast.Name) or left.id not in self.ranges:
                continue
            bounds = opt.bounds(right, self.ranges)
            if bounds is not None:
                self.ranges[left.id] = intersect(self.ranges[left.id], rel, bounds)
                if isinstance(right, ast.Name) and rel in (ast.Gt, ast.GtE, ast.Eq):
                    self.add_edge(left.id, right.id)
                    if rel is ast.Gt:
                        self.ranges["gt", left.id, right.id] = True
                    complement = self.ranges.get(("complement", left.id))
                    if complement is not None:
                        # right <= MAX - complement on this branch.
                        self.ranges["sum", right.id, complement] = True
                        self.ranges["sum", complement, right.id] = True

    def safe(self, node):
        if opt.bounds(node, self.ranges) is not None:
            return True
        if isinstance(node, ast.BinOp):
            x, y = node.left, node.right
            if isinstance(node.op, ast.Add) and isinstance(x, ast.Name) and isinstance(y, ast.Name):
                return ("sum", x.id, y.id) in self.ranges
            if (isinstance(node.op, ast.Sub) and literal(y) and y.value == 1
                    and isinstance(x, ast.BinOp) and isinstance(x.op, ast.Sub)
                    and isinstance(x.left, ast.Name) and isinstance(x.right, ast.Name)):
                return ("gt", x.left.id, x.right.id) in self.ranges
        if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub)
                and isinstance(node.left, ast.Name) and isinstance(node.right, ast.Name)
                and node.left.id in self.ranges and node.right.id in self.ranges):
            return False
        # Only a chain of proved, dominating, unsigned inequalities suffices.
        # Stop after 64 edges, including cycles, regardless of program size.
        todo, seen, budget = [node.left.id], set(), 64
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            for other in self.ranges.get(("below", name), ()):
                if not budget:
                    return False
                budget -= 1
                if other == node.right.id:
                    return True
                todo.append(other)
        return False

    def refine_pair(self, low, high, op):
        lows = [opt.bounds(n, self.ranges) for n in low]
        highs = [opt.bounds(n, self.ranges) for n in high]
        if None in lows or None in highs:
            return
        pairs = [tuple((h << 64) + l for h, l in zip(hi, lo))
                 for hi, lo in zip(highs, lows)]
        narrowed = [intersect(pairs[j], rel, pairs[1-j]) for j, rel in enumerate((op, SWAP[op]))]
        for j, (start, end) in enumerate(narrowed):
            upper = start >> 64, end >> 64
            if isinstance(high[j], ast.Name):
                name = high[j].id
                self.ranges[name] = intersect(self.ranges[name], ast.Eq, upper)
            if upper[0] == upper[1] and isinstance(low[j], ast.Name):
                name = low[j].id
                lower = start & opt.MAX, end & opt.MAX
                self.ranges[name] = intersect(self.ranges[name], ast.Eq, lower)
        # Only equal high limbs make a pair comparison a low-word comparison.
        if len({n >> 64 for interval in narrowed for n in interval}) == 1:
            self.refine(ast.Compare(low[0], [op()], [low[1]]))

    def learn(self, body, i, test):
        if comparison(test):
            self.refine(test)
            lowered = ordered_guard(body, i, test)
            if lowered is not None:
                self.refine(lowered)
            else:
                pair = ordered_guard(body, i, test, wide=True)
                if pair:
                    self.refine_pair(*pair)

    def bind(self, name, expr):
        if (isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Sub)
                and literal(expr.left) and expr.left.value == opt.MAX
                and isinstance(expr.right, ast.Name) and expr.right.id in self.ranges):
            self.ranges["complement", name] = expr.right.id
        if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                and expr.func.id in self.native.functions):
            self.ranges[name] = self.native.infer(expr, self.ranges).interval
        else:
            bound = opt.bounds(expr, self.ranges)
            # A checked unsigned subtraction that has already succeeded
            # cannot exceed its minuend. Retain the original underflow check.
            if bound is None and isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Sub):
                upper = opt.bounds(expr.left, self.ranges)
                if upper:
                    bound = (0, upper[1])
            self.ranges[name] = bound or WORD

    def pure_key(self, expr):
        # Only a dominating successful let can populate this cache. Native
        # scalar bodies are restricted to parameters, arithmetic and earlier
        # pure functions. Never reuse a field read or mutable call argument.
        if isinstance(expr, ast.BinOp) and opt.bounds(expr, self.ranges) is not None:
            return ast.dump(expr)
        if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                and expr.func.id in self.native.functions and not expr.keywords
                and all(opt.bounds(arg, self.ranges) is not None for arg in expr.args)):
            return ast.dump(expr)
        return None
