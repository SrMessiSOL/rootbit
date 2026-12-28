"""Interprocedural facts for checked, pure native u64 expressions."""
import ast
from collections import Counter
from dataclasses import dataclass

from . import opt


WORD = (0, opt.MAX)


def hull(a, b):
    return min(a[0], b[0]), max(a[1], b[1])


@dataclass(frozen=True)
class CheckedU64:
    """Range on success, separately from whether evaluation can fail."""
    interval: tuple[int, int] = WORD
    total: bool = False


def expression_slots(node):
    """Estimate direct slots for a total expression, including wide literals.

    A complex right operand spills the left, then moves the result and
    reloads the spill. Treat a variable as one frame load and ignore
    possible later coalescing in both alternatives.
    """
    if isinstance(node, ast.Name):
        return 1
    if isinstance(node, ast.Constant):
        return 1 + int(node.value >= 1 << 31)
    if not isinstance(node, ast.BinOp):
        return 1 << 30
    right = node.right
    result = expression_slots(node.left) + 1
    if isinstance(right, ast.Constant) and 0 <= right.value < 1 << 31:
        return result
    return result + expression_slots(right) + (3 if isinstance(right, ast.BinOp) else 0)


def inline_budget(args, shared):
    # Evaluate, spill and reload arguments, then call. A unique site can
    # also reclaim the callee's parameter stores and two return slots.
    # Require two slots of headroom when duplicating a shared expression.
    call = sum(expression_slots(a) + 2 for a in args) + 1
    return call - 2 if shared else call + len(args) + 2


def argument_orders(params, args, scope, fields):
    """Rename proved unsigned comparisons. Never copy caller identifiers."""
    edges = set()
    # Native scalar functions have at most four arguments.
    if len(params) != len(args) or len(args) > 4:
        return edges
    for i, left in enumerate(args):
        for j, right in enumerate(args):
            if i == j:
                continue
            names = (isinstance(left, ast.Name) and isinstance(right, ast.Name)
                     and left.id in scope and right.id in scope
                     and (left.id == right.id or ("ge", left.id, right.id) in scope))
            if names or (fields is not None and fields.ordered(left, right, scope)):
                edges.add(("ge", params[i], params[j]))
    return edges


class NativeFacts:
    def __init__(self, program):
        self.functions = {k: v for k, v in getattr(program, "functions", {}).items()
                          if k.startswith("__rbi_leaf_")}
        self.incoming = {}
        self.orders = {}
        self.uses = Counter()
        if self.functions:
            for _, words in program.body:
                for expr in words:
                    if isinstance(expr, ast.expr):
                        self.count(expr)
            for _, expr in program.functions.values():
                self.count(expr)

    def count(self, expr):
        self.uses.update(n.func.id for n in ast.walk(expr)
                         if isinstance(n, ast.Call) and isinstance(n.func, ast.Name))

    def infer(self, expr, facts, *, fields=None, orders=False):
        """Bound work across the call DAG, including repeated subtrees."""
        budget = 128

        def visit(node, scope):
            nonlocal budget
            if budget <= 0:
                return CheckedU64()
            budget -= 1
            # Only the caller's actual operands refer to its account and
            # snapshot facts. A callee can use the same parameter names.
            if fields is not None and scope is facts and isinstance(node, (ast.Attribute, ast.Name)):
                bound = fields.bounds(node, facts)
                return CheckedU64() if bound is None else CheckedU64(bound, True)
            if isinstance(node, (ast.Name, ast.Constant)):
                value = opt.bounds(node, scope)
                return CheckedU64() if value is None else CheckedU64(value, True)
            if isinstance(node, ast.BinOp):
                a, b = visit(node.left, scope), visit(node.right, scope)
                result = opt.binary_bounds(node, a.interval, b.interval, scope)
                if result is not None:
                    return CheckedU64(result, a.total and b.total)
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in self.functions and not node.keywords):
                params, body = self.functions[node.func.id]
                if len(node.args) == len(params):
                    args = [visit(arg, scope) for arg in node.args]
                    local = dict(zip(params, (a.interval for a in args)))
                    if orders:
                        edges = argument_orders(params, node.args, scope, fields if scope is facts else None)
                        local.update(dict.fromkeys(edges, True))
                    result = visit(body, local)
                    return CheckedU64(result.interval, result.total and all(a.total for a in args))
            return CheckedU64()

        return visit(expr, facts)

    def record(self, name, args, scope, *, fields=None, orders=False):
        # Called for every emitted site, in caller-before-callee order.
        # An unknown operand contributes the full word.
        bounds = tuple(self.infer(arg, scope, fields=fields, orders=orders).interval for arg in args)
        if orders:
            params, _ = self.functions[name]
            # A single unguarded caller rules out the edge for the shared body.
            site = argument_orders(params, args, scope, fields)
            self.orders[name] = self.orders.get(name, site) & site
        if name in self.incoming:
            bounds = tuple(hull(a, b) for a, b in zip(bounds, self.incoming[name], strict=True))
        self.incoming[name] = bounds

    def parameters(self, name, params):
        scope = dict(zip(params, self.incoming.get(name, (WORD,) * len(params)), strict=True))
        scope.update(dict.fromkeys(self.orders.get(name, ()), True))
        return scope

    def expand(self, call, scope):
        """Inline only cheap, total calls with trivial immutable operands."""
        name = call.func.id
        params, body = self.functions[name]
        if not all(isinstance(arg, (ast.Name, ast.Constant)) and
                   opt.bounds(arg, scope) is not None for arg in call.args):
            return None
        if not self.infer(call, scope).total or any(isinstance(n, ast.Call) for n in ast.walk(body)):
            return None
        order = []
        arguments = dict(zip(params, call.args, strict=True))

        def substitute(node):
            if isinstance(node, ast.Name):
                order.append(node.id)
                return arguments.get(node.id, node)
            if isinstance(node, ast.BinOp):
                return ast.BinOp(substitute(node.left), node.op, substitute(node.right))
            return node

        replacement = substitute(body)
        if (order == list(params)
                and expression_slots(replacement) <= inline_budget(call.args, self.uses[name] != 1)):
            return replacement
        return None
