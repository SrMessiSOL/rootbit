"""Checked integer reference semantics for the experimental contract IR."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Integer:
    signed: bool
    bits: int

    def __post_init__(self):
        if type(self.signed) is not bool or type(self.bits) is not int or self.bits not in (8, 16, 32, 64, 128):
            raise ValueError("unsupported integer")

    @property
    def name(self):
        return ("i" if self.signed else "u") + str(self.bits)

    @property
    def limits(self):
        bound = 1 << (self.bits - int(self.signed))
        return (-bound if self.signed else 0, bound - 1)

    def check(self, value):
        if type(value) is not int:
            raise TypeError(self.name)
        lo, hi = self.limits
        if not lo <= value <= hi:
            raise OverflowError(self.name)
        return value

    def cast(self, value, target):
        return TYPES[target].check(self.check(value))

    def eval(self, op, left, right=None):
        a = self.check(left)
        if op == "neg":
            if right is not None:
                raise TypeError("unary negation")
            return self.check(-a)
        b = self.check(right)
        if op == "add":
            return self.check(a + b)
        if op == "sub":
            return self.check(a - b)
        if op == "mul":
            return self.check(a * b)
        if op in ("div", "rem"):
            if b == 0:
                raise ZeroDivisionError(self.name)
            magnitude = abs(a) // abs(b)
            q = self.check(-magnitude if (a < 0) != (b < 0) else magnitude)
            return q if op == "div" else self.check(a - q * b)
        if op == "cmp":
            return (a > b) - (a < b)
        raise ValueError(op)


TYPES = {t.name: t for signed in (False, True) for bits in (8, 16, 32, 64, 128)
         for t in [Integer(signed, bits)]}
