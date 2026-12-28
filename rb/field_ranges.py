"""Arithmetic facts for checked loads of fixed account members.

The loads still execute. These facts are never used to erase a statement,
skip a memory check, or cache a value read from an account.
"""
import ast

from . import opt
from .language import SIZES
from .typed_ranges import SWAP, comparison, intersect


class FieldRanges:
    def __init__(self, program):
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

    def bind(self, name, expr, immutable):
        # Save a bound on the immutable result, never on a subsequent load.
        # Keep this separate from Facts, which can also erase source guards.
        self.snapshots.pop(name, None)
        if any(isinstance(n, ast.Attribute) for n in ast.walk(expr)):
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

    def bounds(self, node, immutable):
        key = self.member(node)
        if key is not None:
            return self.limit(key)
        if isinstance(node, ast.Name) and node.id in immutable and node.id in self.snapshots:
            lo, hi = immutable[node.id]
            start, stop = self.snapshots[node.id]
            return intersect((lo, hi), ast.Eq, (start, stop))
        if not isinstance(node, ast.BinOp):
            return opt.bounds(node, immutable)
        left, right = self.bounds(node.left, immutable), self.bounds(node.right, immutable)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Sub):
            for field, other, side in ((node.left, node.right, True), (node.right, node.left, False)):
                if (isinstance(other, ast.Name) and other.id in immutable
                        and (self.member(field), other.id, side) in self.orders and left[1] >= right[0]):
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
        """Forget premises before joins, calls, loop tests and unknown effects.

        For an assignment we can forget its destination even before computing
        the RHS. Distinct names alone do not prove disjoint account bytes.
        """
        if row[0] in ("require", "if", "let", "var"):
            return
        if row[0] in ("end", "else", "done", "while", "for"):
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
