"""Bounded account tails and SPL interface validation for checked sBPF."""

from .language import address, SPL, SPL22, check
from .sbpf import FP


def program(c):
    other, done = c.label(), c.label()
    for key, fail in [(SPL, other), (SPL22, c.error(5))]:
        for off in range(0, 32, 8):
            c.load(2, 1, 8 + off)
            c.const(3, int.from_bytes(address(key)[off : off + 8], "little"))
            c.branch("!=", 2, 3, fail, reg=True)
        c.jump(done)
        if key == SPL:
            c.mark(other)
    c.mark(done)
    c.cached_key = None


def parse_asset(c, a):
    mint = "mint_any" in a.flags
    size = 82 if mint else 165
    c.check("<", 2, size, 7)
    c.check("==", 2, 355, 7)
    if mint:
        c.load(2, 1, 133, 1)
        c.check("!=", 2, 1, 7)
    else:
        c.token_state(a)
    c.load(2, 1, 80)
    done = c.label()
    c.branch("==", 2, size, done)
    c.check("<", 2, 166, 7)
    c.key_constant(1, 40, address(SPL22), c.abi_errors.get("owner." + a.name, 7))
    c.load(2, 1, 253, 1)
    c.check("!=", 2, 1 if mint else 2, 7)
    c.load(2, 1, 80)
    c.mark(done)
    c.cached_key = None


def count(c, n, limit):
    c.check("<", 2, n, 1)
    c.check(">", 2, n + limit, 1)
    c.alu("-", 2, n)
    c.extra = c.reserve(8)
    c.store(FP, c.extra, 2)


def tail(c, limit):
    # Each full ABI record occupies 10336 + align8(data_len) bytes.
    c.start_extra = c.reserve(8)
    c.store(FP, c.start_extra, 1)
    c.load(3, FP, c.extra)
    end = c.label()
    for i in range(limit):
        c.branch("==", 3, i, end)
        c.load(2, 1, 0, 1)
        c.check("!=", 2, 255, 2)
        mode = c.p.remaining[2]
        if mode != "readonly":
            offset = 1 if mode == "signers" else 2
            c.load(2, 1, offset, 1)
            c.check("!=", 2, 1, offset + 2)
        advance(c)
    c.mark(end)
    c.cached_key = None


def advance(c):
    c.load(2, 1, 80)
    c.alu("+", 2, 10343)
    c.alu("&", 2, -8)
    c.alu("+", 1, 2, reg=True)


def forward(c, n, limit, meta, infos):
    # Use runtime slice lengths, never expose unused stack slots.
    c.load(1, FP, c.start_extra)
    c.load(3, FP, c.extra)
    end = c.label()
    for i in range(limit):
        c.branch("==", 3, i, end)
        m = meta + 16 * (n + i)
        a = infos + 56 * (n + i)
        c.pointer(2, 1, 8)
        c.store(FP, m, 2)
        c.store(FP, a, 2)
        c.frame_const(m + 8, {"readonly": 0, "writable": 1, "signers": 256}[c.p.remaining[2]])
        for off, field in [(8, 72), (24, 88), (32, 40)]:
            c.frame_ptr(a + off, 1, field)
        c.load(2, 1, 80)
        c.store(FP, a + 16, 2)
        c.frame_const(a + 40, -1)
        c.load(2, 1, 1, 4)
        c.alu("&", 2, 0xFFFFFF)
        c.store(FP, a + 48, 2)
        advance(c)
    c.mark(end)
