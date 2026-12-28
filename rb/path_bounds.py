"""Path-local bounds for unsigned words on straight-line and expanded loop IR.

Facts are about decoded inputs and local copies only. A taken check applies
to later statements. Joins retain only bounds valid on both incoming edges.
No assumptions about account data, call results or native loop back edges.
"""
import ast

from . import opt
from .typed_ranges import INVERSE, SWAP, comparison, intersect, literal

WORD = (0, opt.MAX)


def offset(expr):
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
        for x, k in ((expr.left, expr.right), (expr.right, expr.left)):
            if isinstance(x, ast.Name) and literal(k):
                return x.id, k.value


def interval(expr, ranges):
    # x - floor(x/k) is monotone. The lost correlation otherwise gives
    # a negative lower bound even for positive x and a constant k > 1.
    if (isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Sub)
            and isinstance(expr.left, ast.Name) and expr.left.id in ranges
            and isinstance(expr.right, ast.BinOp) and isinstance(expr.right.op, ast.Div)
            and isinstance(expr.right.left, ast.Name) and expr.right.left.id == expr.left.id
            and literal(expr.right.right) and expr.right.right.value):
        k = expr.right.right.value
        return tuple(v - v//k for v in ranges[expr.left.id])
    return opt.bounds(expr, ranges)


class PathBounds:
    def __init__(self, program):
        self.words = {name: (0, 255) if kind == "u8" else WORD
                      for name, (_, kind) in program.inputs.items() if kind in ("u8", "u64")}
        self.offsets = {}
        self.origins = {k: object() for k in self.words}
        self.stack = []
        self.safe = set()

    def refine(self, expr, inverse=False):
        if not comparison(expr):
            return
        op = type(expr.ops[0])
        if inverse:
            op = INVERSE[op]
        a, b = expr.left, expr.comparators[0]
        for left, relation, right in ((a, op, b), (b, SWAP[op], a)):
            if isinstance(left, ast.Name) and left.id in self.words:
                bound = interval(right, self.words)
                if bound:
                    # An unchanged copy denotes exactly the same word.
                    for key in self.words:
                        if self.origins[key] is self.origins[left.id]:
                            self.words[key] = intersect(self.words[key], relation, bound)

    def before(self, row):
        self.safe.clear()
        for expr in row:
            if isinstance(expr, ast.expr):
                for node in ast.walk(expr):
                    if isinstance(node, ast.BinOp) and interval(node, self.words) is not None:
                        self.safe.add(node)

    def after(self, row):
        self.safe.clear()
        head = row[0]
        if head == "require":
            self.refine(row[1])
        elif head == "if":
            self.stack.append((self.words.copy(), self.offsets.copy(), self.origins.copy(), row[1], None))
            self.refine(row[1])
        elif head == "else":
            words, offsets, origins, test, _ = self.stack[-1]
            self.stack[-1] = words, offsets, origins, test, (self.words, self.offsets)
            self.origins = origins.copy()
            self.words, self.offsets = words.copy(), offsets.copy()
            self.refine(test, inverse=True)
        elif head == "end":
            words, offsets, origins, test, first = self.stack.pop()
            if first is None:
                first = self.words, self.offsets
                self.words, self.offsets, self.origins = words, offsets, origins
                self.refine(test, inverse=True)
            other, aliases = first
            self.words = {k: (min(other[k][0], self.words[k][0]), max(other[k][1], self.words[k][1]))
                          for k in words if k in self.words and k in other}
            self.origins = {k: object() for k in self.words}
            self.offsets = {k: v for k, v in self.offsets.items()
                            if k in self.words and aliases.get(k) == v and v[0] in self.words}
        elif ((head in ("let", "var") and len(row) == 4 and row[2] == "=")
              or (len(row) == 3 and row[1] == "=" and head in self.words)):
            name, expr = row[-3], row[-1]
            # Success of a division or remainder establishes a nonzero
            # divisor only after that statement. Never hoist the first error.
            if (isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Div, ast.Mod))
                    and isinstance(expr.right, ast.Name) and expr.right.id in self.words):
                key = expr.right.id
                self.words[key] = intersect(self.words[key], ast.NotEq, (0, 0))
            value = interval(expr, self.words)
            link = offset(expr)
            # An immutable copy snapshots the current denominator. Retain the
            # underlying x + constant relation, never the intermediate name.
            # Reassigning x invalidates every such snapshot below. Joins
            # require this exact relation on both incoming edges.
            if head == "let" and isinstance(expr, ast.Name) and expr.id in self.words:
                link = self.offsets.get(expr.id)
            self.offsets = {k: v for k, v in self.offsets.items() if name not in (k, v[0])}
            if link and link[0] in self.words and name != link[0] and value is not None:
                self.offsets[name] = link
            self.words[name] = value or WORD
            self.origins[name] = self.origins[expr.id] if isinstance(expr, ast.Name) and expr.id in self.words and expr.id != name else object()
        elif "=" in row and len(row) >= 5 and row[1] == ".":
            # A field write cannot change a previously copied scalar.
            pass
        else:
            # Opaque effects can also appear inside a branch. Dropping
            # keys here causes the join to discard them on both edges.
            self.origins.clear()
            self.words.clear()
            self.offsets.clear()
