"""Physical ABI for resolved actions. Record offsets exclude the loader header."""
from .integers import TYPES

HEADER = 88
KEY = 8
OWNER = 40
LENGTH = 80


def width(kind):
    return 32 if kind == "pubkey" else TYPES[kind].bits // 8


class Layout:
    def __init__(self, op, *, discriminator=None):
        self.op = op
        self.offsets = {}
        self.sizes = {r.name: 0 for r in op.roles}
        self.prefix = bytes([op.tag]) if discriminator is None else discriminator
        if not isinstance(self.prefix, bytes) or len(self.prefix) not in (1, 8):
            raise ValueError("expected one or eight discriminator bytes")
        self.size = len(self.prefix)
        for f in op.inputs:
            self.offsets[f] = self.size
            self.size += width(f.kind)
        for f in op.fields:
            self.offsets[f] = self.sizes[f.owner]
            self.sizes[f.owner] += width(f.kind)

    def address(self, f):
        if not f.owner:
            return self.offsets[f]
        return KEY if f.name == "key" else HEADER + self.offsets[f]

    def describe(self):
        if len(self.prefix) != 1:
            raise ValueError("the experimental SDK only supports single-byte tags")

        def member(f):
            return dict(name=f.name, kind=f.kind, offset=self.offsets[f])

        roles = [dict(name=r.name, access=r.access, signer=r.signer,
                      fields=[member(f) for f in self.op.fields if f.owner == r.name])
                 for r in self.op.roles]
        return dict(name=self.op.name, tag=self.op.tag, accounts=roles,
                    inputs=list(map(member, self.op.inputs)), size=self.size)
