"""One fixed serialized ABI per handler. Keys and amounts stay symbolic."""
import z3 as z

from rb.language import address
from tools.custody.proof_model import ATA, SPL, check, layout


def word(value):
    return z.BitVecVal(value, 64)


def add(ptr, off):
    check(isinstance(ptr, tuple) and len(ptr) == 2, "expected a relocatable pointer")
    return ptr[0], ptr[1] + off


def put(mem, ptr, off, value, size=8):
    base, start = add(ptr, off)
    check(base == "input" or base == "stack" and -4096 <= start <= -size, "stack write out of range")
    if type(value) is int:
        value = z.BitVecVal(value, size * 8)
    check(size == 8 if isinstance(value, tuple) else z.is_bv(value) and value.size() >= size * 8,
          "invalid or partial pointer store")
    for i in range(size):
        mem[base, start + i] = (value, i)


def read(mem, ptr, off=0, size=8):
    base, start = add(ptr, off)
    data = [mem[base, start+i] for i in range(size)]
    p, offset = data[0]
    if isinstance(p, tuple):
        check(size == 8 and all(isinstance(v, tuple) and v == p and j == i for i, (v, j) in enumerate(data)),
              "partial pointer read")
        return p
    check(all(z.is_bv(v) for v, _ in data), "mixed pointer and scalar")
    if all(v is p and j == offset+i for i, (v, j) in enumerate(data)):
        # A contiguous read from a single intact store is the original
        # expression, avoiding independent carries per extracted byte.
        x = p if offset == 0 and p.size() == size*8 else z.Extract(8*(offset+size)-1, 8*offset, p)
    else:
        x = z.Concat(*[z.Extract(8*j+7, 8*j, v) for v, j in reversed(data)])
    return z.simplify(z.ZeroExt(max(0, 64 - size*8), x))


def equal(x, y):
    if isinstance(x, tuple) or isinstance(y, tuple):
        ok = isinstance(x, tuple) and isinstance(y, tuple) and x == y
    else:
        ok = z.is_true(z.simplify(x == y))
        if not ok:
            # Reassembly of an unaligned field can expose low-word
            # simplifications that obscure syntactic identity.
            solver = z.SolverFor("QF_BV")
            solver.set(timeout=5000)
            ok = solver.check(x != y) == z.unsat
    if not ok:
        raise ValueError(f"descriptor mismatch {x} vs {y}")


def key(text):
    return z.BitVecVal(int.from_bytes(address(text), "little"), 256)


class ABI:
    def __init__(self, name, tag, analysis, native):
        self.name, self.tag = name, tag
        self.timed = name != "vault"
        self.linear = name == "vesting" and tag == 1
        self.native = native
        self.quotient, self.div_status = z.BitVecs("muldiv_return muldiv_status", 64)
        inputs, fields = layout(name, tag, analysis)
        self.initial, self.base, self.fields = {}, {}, {}
        self.slot = z.BitVec("clock_slot", 64)
        self.credit = z.BitVec("maker_after_token_close", 64)
        self.pid = z.BitVec("program_id", 256)
        self.rate = z.ZeroExt(32, z.BitVec("rent_rate", 32))
        self.pda = {k: z.BitVec(k + ".derived", 256) for k in ("state", "custody")}
        self.bump = {k: z.BitVec(k + ".bump", 8) for k in self.pda}
        self.before = {}
        def field(ptr, pos, label, size, bits=None):
            x = z.BitVec(label, bits or size*8)
            put(self.initial, ptr, pos, z.ZeroExt(size*8-x.size(), x), size)
            self.before[label] = read(self.initial, ptr, pos, size)

        state_end = 88
        for label, kind in fields:
            size = 32 if kind == "pubkey" else 8
            self.fields[label] = state_end, size
            state_end += size
        self.space = state_end - 88
        roles = [role.name for role in analysis.roles] + (["system"] if tag == 0 else []) + ["spl"]
        self.sizes = {k: 0 for k in roles}
        self.sizes.update(state=self.space if tag else 0, custody=165, wallet=165)
        if tag == 0:
            self.sizes["mint"] = 82
        put(self.initial, ("input", 0), 0, len(roles))
        cursor = 8
        for role in roles:
            p = self.base[role] = ("input", cursor)
            put(self.initial, p, 0, 255, 1)
            for i, attr in enumerate(("signer", "writable", "executable"), 1):
                field(p, i, f"{role}.{attr}", 1, 1)
            put(self.initial, p, 4, self.sizes[role], 4)
            for i, attr in enumerate(("key", "owner")):
                field(p, 8+32*i, f"{role}.{attr}", 32)
            field(p, 72, role + ".lamports", 8)
            put(self.initial, p, 80, self.sizes[role])
            if role in ("custody", "wallet"):
                for attr, offset, size in (("mint", 88, 32), ("authority", 120, 32), ("balance", 152, 8),
                                           ("delegate_option", 160, 4), ("status", 196, 1),
                                           ("close_authority_option", 217, 4)):
                    field(p, offset, f"{role}.{attr}", size)
            if role == "state" and tag:
                for label, (offset, size) in self.fields.items():
                    field(p, offset, "state." + label, size)
            cursor += 10336 + ((self.sizes[role] + 7) & ~7)
        length = ("input", cursor)
        self.wire = add(length, 8)
        self.width = 25 if self.timed else 17
        put(self.initial, length, 0, self.width)
        put(self.initial, self.wire, 0, tag, 1)
        for i, (label, _) in enumerate(inputs[1:]):
            field(self.wire, 1 + 8*i, label, 8)
        put(self.initial, self.wire, self.width, self.pid, 32)
        self.regs = {1: ("input", 0), 2: word(len(roles)), 3: length, 4: word(tag),
                     5: word(self.width), 10: ("stack", 0)}

    def seeds(self, mem, desc, count, role, signing=False):
        equal(count, 3 + int(signing))
        b = self.before
        expected = ([(len(self.name), int.from_bytes(self.name.encode(), "little")),
                     (32, b["maker.key"]), (8, b["id"])] if role == "state" else
                    [(32, b[k + ".key"]) for k in ("state", "spl", "mint")])
        if signing:
            expected.append((1, z.ZeroExt(56, self.bump[role])))
        for i, (size, value) in enumerate(expected):
            equal(read(mem, desc, i*16+8), size)
            equal(read(mem, read(mem, desc, i*16), 0, size), value)

    def derive(self, r, mem, role):
        self.seeds(mem, r[1], r[2], role)
        equal(read(mem, r[3], 0, 32), self.pid if role == "state" else key(ATA))
        check(r[4][0] == r[5][0] == "stack", "unexpected derivation output")
        put(mem, r[4], 0, self.pda[role], 32)
        put(mem, r[5], 0, self.bump[role], 1)

    def invoke(self, r, mem, kind):
        """Check the full SolInstruction, signer seeds and account-info bindings."""
        opening = kind == "create"
        if opening:
            roles, flags, length = ("maker", "state"), (257, 257), 52
        elif kind == "close":
            roles, flags, length = ("custody", "maker", "state"), (1, 1, 256), 1
        else:
            roles = ("wallet", "custody", "maker") if not self.tag else ("custody", "wallet", "state")
            flags, length = (1, 1, 256), 9
        ix, info = r[1], r[2]
        equal(read(mem, ix), add(self.base["system" if opening else "spl"], 8))
        equal(read(mem, ix, 16), len(roles))
        equal(read(mem, ix, 32), length)
        equal(r[3], len(roles))
        meta, data = read(mem, ix, 8), read(mem, ix, 24)
        for i, role in enumerate(roles):
            p = self.base[role]
            equal(read(mem, meta, 16*i), add(p, 8))
            equal(read(mem, meta, 16*i+8, 2), flags[i])
            for pos, off in ((0, 8), (8, 72), (24, 88), (32, 40)):
                equal(read(mem, info, 56*i+pos), add(p, off))
            equal(read(mem, info, 56*i+16), read(mem, p, 80))
            equal(read(mem, info, 56*i+48, 3), read(mem, p, 1, 3))
        signed = opening or self.tag != 0
        equal(r[5], int(signed))
        if signed:
            self.seeds(mem, read(mem, r[4]), read(mem, r[4], 8), "state", signing=True)
        if opening:
            equal(read(mem, data, 0, 4), 0)
            equal(read(mem, data, 4), self.rate * (128 + self.space))
            equal(read(mem, data, 12), self.space)
            equal(read(mem, data, 20, 32), self.pid)
            # Successful System CreateAccount, fixed zeroed data and new owner.
            p = self.base["state"]
            put(mem, p, 40, self.pid, 32)
            put(mem, p, 72, read(mem, data, 4))
            put(mem, p, 80, self.space)
            put(mem, p, 88, 0, self.space)
        elif kind == "close":
            equal(read(mem, data, 0, 1), 9)
            # Successful CloseAccount updates the outer record and the
            # SolAccountInfo length in the caller's frame.
            put(mem, self.base["custody"], 72, 0)
            put(mem, self.base["custody"], 80, 0)
            put(mem, info, 16, 0)
        else:
            equal(read(mem, data, 0, 1), 3)
            quantity = read(mem, data, 1)
            src, dst = (self.base[k] for k in roles[:2])
            put(mem, src, 152, read(mem, src, 152) - quantity)
            put(mem, dst, 152, read(mem, dst, 152) + quantity)
            return quantity
