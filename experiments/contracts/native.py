"""Checked integer lowering for resolved operations using the existing sBPF assembler.

Values use unsigned magnitude and a sign bit. A=(r1,r2,r3), B=(r4,r5,r6),
least significant word first. r0,r7,r8,r9 are scratch. No host arithmetic
or input-dependent code generation is used to execute an operation.
"""
from rb.compiler import Compiler
from rb.sbpf import FP
from .integers import TYPES
from .semantic import Store, width

OVERFLOW = 11
ZERO = 12
MASK = (1 << 64) - 1


class Native(Compiler):
    def sh(self, reg, n):
        self.emit(0x67 if n > 0 else 0x77, reg, imm=abs(n))

    def ar(self, op, dst, src):
        self.alu(op, dst, src, reg=True)

    def start(self, operation):
        self.parse_input()
        self.ptr = {"": self.in_data}
        for name, a in self.p.accounts.items():
            self.ptr[name] = self.reserve(8)
            self.store(FP, self.ptr[name], self.base(a))
        self.load(0, FP, self.in_data)
        self.load(1, 0, 0, 1)
        self.check("!=", 1, operation.tag, 211)
        for stmt in operation.body:
            if isinstance(stmt, Store):
                self.assign_value(stmt)
            else:
                self.guard(stmt)
        return self.link()[0]

    def address_of(self, f, r):
        self.load(r, FP, self.ptr[f.owner])

    def complement(self, bits):
        # Two's complement at exactly the source or destination width.
        self.alu("^", 1, -1)
        self.alu("+", 1, 1)
        if bits == 128:
            self.alu("^", 2, -1)
            skip = self.label()
            self.branch("!=", 1, 0, skip)
            self.alu("+", 2, 1)
            self.mark(skip)
        elif bits < 64:
            self.const(0, (1 << bits) - 1)
            self.ar("&", 1, 0)

    def nonzero(self, lo, hi):
        self.mov(0, lo)
        self.ar("|", 0, hi)

    def limit(self, bound):
        high, low = divmod(bound, 1 << 64)
        if high == 0:
            self.check("!=", 2, 0, OVERFLOW)
        elif high != MASK:
            self.const(0, high)
            self.check(">", 2, 0, OVERFLOW, reg=True)
        if low != MASK:
            done = self.label()
            if high:
                self.branch("<", 2, 0, done, reg=True)
            self.const(0, low)
            self.check(">", 1, 0, OVERFLOW, reg=True)
            self.mark(done)

    def checked(self, kind):
        typ = TYPES[kind]
        lo, hi = typ.limits
        self.nonzero(1, 2)
        nz = self.label()
        self.branch("!=", 0, 0, nz)
        self.const(3, 0)
        self.mark(nz)
        if not typ.signed:
            self.check("!=", 3, 0, OVERFLOW)
            self.limit(hi)
        else:
            pos, done = self.label(), self.label()
            self.branch("==", 3, 0, pos)
            self.limit(-lo)
            self.jump(done)
            self.mark(pos)
            self.limit(hi)
            self.mark(done)

    def pair(self, lhs, rhs):
        self.value_of(lhs)
        slots = [self.reserve(8) for _ in range(3)]
        for r, slot in enumerate(slots, 1):
            self.store(FP, slot, r)
        self.value_of(rhs)
        for r, slot in enumerate(slots, 1):
            self.mov(r + 3, r)
            self.load(r, FP, slot)
        self.frame -= 24

    def value_of(self, x):
        typ = TYPES[x.kind]
        if x.op == "const":
            n, = x.args
            self.const(1, abs(n) & MASK)
            self.const(2, abs(n) >> 64)
            self.const(3, int(n < 0))
            return
        if x.op == "load":
            f, = x.args
            self.address_of(f, 0)
            self.load(1, 0, f.offset, min(8, width(x.kind)))
            if typ.bits == 128:
                self.load(2, 0, f.offset + 8)
            else:
                self.const(2, 0)
            self.const(3, 0)
            if typ.signed:
                self.mov(3, 2 if typ.bits == 128 else 1)
                self.sh(3, 1 - min(64, typ.bits))
                done = self.label()
                self.branch("==", 3, 0, done)
                self.complement(typ.bits)
                self.mark(done)
            return
        if x.op in ("neg", "cast"):
            self.value_of(x.args[0])
            if x.op == "neg":
                self.alu("^", 3, 1)
        else:
            self.pair(*x.args)
            if x.op in ("add", "sub"):
                if x.op == "sub":
                    self.alu("^", 6, 1)
                self.add_signed()
            elif x.op == "mul":
                self.ar("^", 3, 6)
                if typ.bits <= 64:
                    done = self.label()
                    self.branch("==", 4, 0, done)
                    self.const(0, MASK)
                    self.ar("/", 0, 4)
                    self.check(">", 1, 0, OVERFLOW, reg=True)
                    self.mark(done)
                    self.ar("*", 1, 4)
                else:
                    self.multiply()
            elif x.op in ("div", "rem"):
                self.nonzero(4, 5)
                self.check("==", 0, 0, ZERO)
                if x.op == "div":
                    self.ar("^", 3, 6)
                elif typ.signed:
                    # MIN % -1 overflows even though the mathematical remainder is zero.
                    done = self.label()
                    for reg, value in ((3, 1), (6, 1), (4, 1), (5, 0)):
                        self.branch("!=", reg, value, done)
                    self.limit(typ.limits[1])
                    self.mark(done)
                if typ.bits <= 64:
                    self.ar("/" if x.op == "div" else "%", 1, 4)
                else:
                    self.divide(x.op == "rem")
            else:
                raise ValueError(x.op)
        self.checked(x.kind)

    def less(self, lo, hi, target):
        done = self.label()
        self.branch("<", hi, 5, target, reg=True)
        self.branch(">", hi, 5, done, reg=True)
        self.branch("<", lo, 4, target, reg=True)
        self.mark(done)

    def subtract(self, lo, hi):
        skip = self.label()
        self.branch(">=", lo, 4, skip, reg=True)
        self.alu("-", hi, 1)
        self.mark(skip)
        self.ar("-", lo, 4)
        self.ar("-", hi, 5)

    def add(self, lo, hi):
        self.ar("+", hi, 5)
        self.check("<", hi, 5, OVERFLOW, reg=True)
        self.ar("+", lo, 4)
        done = self.label()
        self.branch(">=", lo, 4, done, reg=True)
        self.alu("+", hi, 1)
        self.check("==", hi, 0, OVERFLOW)
        self.mark(done)

    def add_signed(self):
        same, swap, done = self.label(), self.label(), self.label()
        self.branch("==", 3, 6, same, reg=True)
        self.less(1, 2, swap)
        self.subtract(1, 2)
        self.jump(done)
        self.mark(swap)
        for r in (1, 2, 3):
            self.mov(0, r)
            self.mov(r, r + 3)
            self.mov(r + 3, 0)
        self.subtract(1, 2)
        self.jump(done)
        self.mark(same)
        self.add(1, 2)
        self.mark(done)

    def double(self, lo, hi):
        self.sh(hi, 1)
        self.mov(0, lo)
        self.sh(0, -63)
        self.ar("|", hi, 0)
        self.sh(lo, 1)

    def multiply(self):
        # Horner evaluation. A nonzero discarded bit means unsigned overflow.
        self.const(7, 0)
        self.const(8, 0)
        for bit in reversed(range(128)):
            self.mov(0, 8)
            self.sh(0, -63)
            self.check("!=", 0, 0, OVERFLOW)
            self.double(7, 8)
            self.mov(0, 2 if bit >= 64 else 1)
            if bit % 64:
                self.sh(0, -(bit % 64))
            self.alu("&", 0, 1)
            skip = self.label()
            self.branch("==", 0, 0, skip)
            self.add(7, 8)
            self.mark(skip)
        self.mov(1, 7)
        self.mov(2, 8)

    def divide(self, remainder):
        # At step i the remainder fits in the i-bit dividend prefix.
        self.const(7, 0)
        self.const(8, 0)
        for _ in range(128):
            self.double(7, 8)
            self.mov(0, 2)
            self.sh(0, -63)
            self.ar("|", 7, 0)
            self.double(1, 2)
            skip = self.label()
            self.less(7, 8, skip)
            self.subtract(7, 8)
            self.alu("|", 1, 1)
            self.mark(skip)
        if remainder:
            self.mov(1, 7)
            self.mov(2, 8)

    def assign_value(self, stmt):
        dst, x = stmt.dst, stmt.value
        if dst.kind == "pubkey":
            src, = x.args
            self.address_of(src, 4)
            self.address_of(dst, 5)
            for i in range(0, 32, 8):
                self.load(0, 4, src.offset + i)
                self.store(5, dst.offset + i, 0)
            return
        self.value_of(x)
        if TYPES[x.kind].signed:
            done = self.label()
            self.branch("==", 3, 0, done)
            self.complement(TYPES[x.kind].bits)
            self.mark(done)
        self.address_of(dst, 4)
        self.store(4, dst.offset, 1, min(8, width(dst.kind)))
        if width(dst.kind) == 16:
            self.store(4, dst.offset + 8, 2)

    def guard(self, stmt):
        if stmt.lhs.kind == "pubkey":
            a, = stmt.lhs.args
            b, = stmt.rhs.args
            self.address_of(a, 4)
            self.address_of(b, 5)
            different = self.label()
            for i in range(0, 32, 8):
                self.load(1, 4, a.offset + i)
                self.load(2, 5, b.offset + i)
                self.branch("!=", 1, 2, different if stmt.relation == "!=" else self.error(stmt.error), reg=True)
            if stmt.relation == "!=":
                self.jump(self.error(stmt.error))
                self.mark(different)
            return
        self.pair(stmt.lhs, stmt.rhs)
        # Ordered comparison result: 0 less, 1 equal, 2 greater.
        less, greater, smaller, done = [self.label() for _ in range(4)]
        self.branch(">", 3, 6, less, reg=True)
        self.branch("<", 3, 6, greater, reg=True)
        self.less(1, 2, smaller)
        unequal = self.label()
        self.branch("!=", 1, 4, unequal, reg=True)
        self.branch("!=", 2, 5, unequal, reg=True)
        self.const(0, 1)
        self.jump(done)
        self.mark(unequal)
        self.branch("!=", 3, 0, less)
        self.jump(greater)
        self.mark(smaller)
        self.branch("!=", 3, 0, greater)
        self.mark(less)
        self.const(0, 0)
        self.jump(done)
        self.mark(greater)
        self.const(0, 2)
        self.mark(done)
        inverse = {"==":"!=", "!=":"==", "<":">=", ">":"<=", "<=":">", ">=":"<"}
        self.check(inverse[stmt.relation], 0, 1, stmt.error)
