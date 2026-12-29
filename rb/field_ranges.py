"""Arithmetic facts for checked loads of fixed account members.

The loads still execute. These facts are never used to erase a statement,
skip a memory check, or cache a value read from an account.
"""
import ast

from . import opt
from .language import SIZES
from .native_facts import hull
from .typed_ranges import SWAP, comparison, intersect


class FieldRanges:
    def __init__(self, program, native=None):
        self.native = native
        self.members = {}
        for role, account in program.accounts.items():
            if (account.alias or account.size is None or role in (program.group or {})
                    or not {"owned"} <= account.flags <= {"owned", "signer", "mut"}):
                continue
            for field, (offset, kind) in account.fields.items():
                if kind in ("u8", "u64") and 88 <= offset <= 88 + account.size - SIZES[kind]:
                    self.members[role, field] = offset, offset + SIZES[kind]
        self.limits = {}
        self.orders = set()
        self.snapshots = {}
        self.branches = []

    def enter(self):
        self.branches.append((self.limits.copy(), self.orders.copy(), self.snapshots.copy(), None))

    def otherwise(self):
        limits, orders, saved, _ = self.branches[-1]
        self.branches[-1] = limits, orders, saved, (self.limits, self.orders)
        self.limits, self.orders, self.snapshots = limits, orders, saved.copy()

    def leave(self, immutable):
        # Without an explicit else the skipped path has the incoming facts.
        limits, orders, saved, first = self.branches.pop()
        if first is not None:
            limits, orders = first
        self.limits = {k: hull(v, self.limits[k]) for k, v in limits.items() if k in self.limits}
        self.orders = {e for e in orders & self.orders if e[1] in immutable}
        # Only outer immutable bindings survive. A new let in each arm
        # can have the same spelling but represent two distinct values.
        self.snapshots = saved

    def bind(self, name, expr, immutable):
        # Save a bound on the immutable result, never on a subsequent load.
        # Keep this separate from Facts, which can also erase source guards.
        self.snapshots.pop(name, None)
        if any(isinstance(n, ast.Attribute) or isinstance(n, ast.Name) and n.id in self.snapshots
               for n in ast.walk(expr)):
            bound = self.bounds(expr, immutable)
            if bound is not None and bound != immutable[name]:
                self.snapshots[name] = bound

    def member(self, node):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            key = node.value.id, node.attr
            if key in self.members:
                return key
        return None

    def limit(self, key):
        start, stop = self.members[key]
        return self.limits.get(key, (0, (1 << (8 * (stop - start))) - 1))

    def ordered(self, left, right, immutable):
        for field, other, side in ((left, right, True), (right, left, False)):
            if (isinstance(other, ast.Name) and other.id in immutable
                    and (self.member(field), other.id, side) in self.orders):
                return True
        return False

    def bounds(self, node, immutable):
        key = self.member(node)
        if key is not None:
            return self.limit(key)
        if isinstance(node, ast.Name) and node.id in immutable and node.id in self.snapshots:
            lo, hi = immutable[node.id]
            start, stop = self.snapshots[node.id]
            return intersect((lo, hi), ast.Eq, (start, stop))
        if (self.native is not None and isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in self.native.functions):
            # Only the interval on success. The call itself retains its own
            # status check unless the caller separately proves totality.
            return self.native.infer(node, immutable, fields=self).interval
        if not isinstance(node, ast.BinOp):
            return opt.bounds(node, immutable)
        left, right = self.bounds(node.left, immutable), self.bounds(node.right, immutable)
        if left is None or right is None:
            return None
        if (isinstance(node.op, ast.Sub) and left[1] >= right[0]
                and self.ordered(node.left, node.right, immutable)):
            return 0, left[1] - right[0]
        return opt.binary_bounds(node, left, right, immutable)

    def learn(self, test, immutable):
        """The comparison succeeded. Only immutable scalar operands can outlive it."""
        if not comparison(test):
            return
        field, other = test.left, test.comparators[0]
        rel = type(test.ops[0])
        key = self.member(field)
        if key is None:
            key, other, rel = self.member(other), field, SWAP[rel]
        if key is None or not isinstance(other, (ast.Name, ast.Constant)):
            return
        bound = opt.bounds(other, immutable)
        if bound is None:
            return
        self.limits[key] = intersect(self.limit(key), rel, bound)
        if isinstance(other, ast.Name):
            if rel in (ast.Gt, ast.GtE, ast.Eq):
                self.orders.add((key, other.id, True))
            if rel in (ast.Lt, ast.LtE, ast.Eq):
                self.orders.add((key, other.id, False))

    def before(self, row):
        """Forget premises before calls, loop tests and unknown effects.

        For an assignment we can forget its destination even before computing
        the RHS. Distinct names alone do not prove disjoint account bytes.
        """
        # __rbi_call writes two local limbs of a pure wide arithmetic result.
        if row[0] in ("require", "if", "let", "var", "else", "end", "__rbi_call"):
            return
        if len(row) == 3 and row[1] == "=" and isinstance(row[0], str) and row[0].isidentifier():
            # A local assignment (including a lowered order flag) cannot
            # modify a field or an immutable comparison operand.
            return
        if row[0] in ("done", "while", "for"):
            # Never carry a local bound into a new scope using the same name.
            self.snapshots.clear()
        if len(row) == 5 and row[1] == "." and row[3] == "=":
            target = row[0], row[2]
            if target in self.members:
                lo, hi = self.members[target]

                def disjoint(key):
                    start, stop = self.members[key]
                    return key[0] == target[0] and (stop <= lo or start >= hi)

                self.limits = {k: v for k, v in self.limits.items() if disjoint(k)}
                self.orders = {fact for fact in self.orders if disjoint(fact[0])}
                return
        self.limits.clear()
        self.orders.clear()
