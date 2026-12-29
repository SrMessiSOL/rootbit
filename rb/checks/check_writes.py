"""Check the local memory frame of each dynamic write in a standalone Rootbit ELF."""

import argparse
import ast
from functools import lru_cache
from hashlib import sha256
import json
import re
from pathlib import Path
from struct import iter_unpack, unpack_from

from rb import ir
from rb.compiler import Compiler
from rb.language import Program, expression
from rb.project import source

BRANCHES = (0x05, 0x15, 0x1d, 0x55, 0x5d, 0x25, 0x2d, 0x35, 0x3d,
            0xa5, 0xad, 0xb5, 0xbd)


def require(ok, message):
    if not ok:
        raise ValueError(message)


@lru_cache(maxsize=256)
def prove_frame(kind, header, threshold, subtract, displacement, store_bytes=8):
    """Check a machine template once per distinct set of decoded constants."""
    import z3 as z

    # Unsigned registers lifted into integers. Prove each live address and
    # subtraction fits, before relying on ordinary integer arithmetic.
    limit = 1 << 64
    base, length, offset, witness = z.Ints("base length offset witness")
    memory = z.Array("pre", z.IntSort(), z.BitVecSort(8))
    require(store_bytes == 8 or (kind == "region" and store_bytes == 1), "unexpected store width")
    word = z.BitVec("word", 8 * store_bytes)
    first = base + 88 + header
    end = base + 88 + length
    domain = z.And(base >= 0, length >= header, end < limit,
                   offset >= 0, offset < limit)
    if kind in ("word", "region"):
        # The second comparison runs only after the first guard passed.
        if kind == "region":
            # The prologue establishes the fixed extent. Restrict the
            # theorem to the declared field, excluding any later fields.
            domain = z.And(domain, length == header + subtract)
            takes_first = z.BoolVal(True)
            writes = offset <= threshold
        else:
            takes_first = length >= threshold
            writes = z.And(takes_first, offset <= length - subtract)
        within = offset + store_bytes <= length - header
        start = base + offset + displacement
        stop = start + store_bytes
        after = memory
        for i in range(store_bytes):
            after = z.Store(after, start+i, z.Extract(8*i+7, 8*i, word))
        readback = (after[first+offset] if store_bytes == 1 else
                    z.Concat(*(after[first+offset+i] for i in reversed(range(8)))))
        payload = z.And(start == first + offset, readback == word)
        safe = z.And(z.Implies(takes_first, length >= subtract),
                     z.Implies(writes, base + offset < limit))
    else:
        require(kind == "clear", "unknown frame kind")
        writes = length != threshold
        within = length > header
        start = base + displacement
        stop = start + length - subtract
        # Contract of a successful sol_memset_ with value zero.
        after = z.Lambda(witness, z.If(z.And(witness >= start, witness < stop),
                                       z.BitVecVal(0, 8), memory[witness]))
        payload = z.And(start == first, stop == end,
                        z.Implies(z.And(first <= witness, witness < end),
                                  after[witness] == 0))
        safe = z.Implies(writes, length >= subtract)

    frame = z.Implies(z.Or(witness < start, witness >= stop),
                      after[witness] == memory[witness])
    allowed = z.And(first <= start, start < stop, stop <= end, frame, payload)
    theorem = z.And(writes == within, safe, z.Implies(writes, allowed))
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(domain)
    for case in (writes, z.Not(writes)):
        require(solver.check(case) == z.sat, "missing write or no-write witness")
    result = solver.check(z.Not(theorem))
    if result != z.unsat:
        why = solver.model() if result == z.sat else solver.reason_unknown()
        raise ValueError(f"unproved {kind} frame for header {header} ({why})")


def target(words, fixed_regions=False):
    if words[0] == "__rbi_zero_tail":
        return "clear", words[1]
    if words[0] == "__rbi_close_owned":
        return "close", words[1]
    if ir.is_tail_store(words):
        lhs = expression(words[:words.index("=")])
        return "word", lhs.args[0].args[0].id
    if fixed_regions and words[0] in ("__rbi_store64", "__rbi_store8"):
        field = expression(words[:words.index("=")]).args[0]
        require(isinstance(field, ast.Attribute) and isinstance(field.value, ast.Name),
                "invalid fixed region")
        return "region", field.value.id
    return None


class TracedCompiler(Compiler):
    """Use existing section remapping to retain PCs across load forwarding."""

    recording = False
    fixed_regions = False

    def boundary(self):
        self.sections.append(("frame boundary", len(self.insns)))

    def statement(self, words):
        site = target(words, self.fixed_regions)
        if site is None:
            return super().statement(words)
        if self.body_index in self.zero_windows:
            _, offset, _ = self.zero_windows[self.body_index]
            if isinstance(offset, ast.Name) and offset.id in self.locals:
                if not hasattr(self, "window_slots"):
                    self.window_slots = {}
                self.window_slots[self.body_index] = self.locals[offset.id][0]
        self.ranges.append((self.body_index, site, len(self.sections)))
        self.boundary()
        self.recording = site[0] in ("word", "region")
        super().statement(words)
        self.recording = False
        self.boundary()

    def value(self, *args, **kwargs):
        if not self.recording:
            return super().value(*args, **kwargs)
        self.recording = False
        self.boundary()
        result = super().value(*args, **kwargs)
        self.boundary()
        self.recording = True
        return result


def decode(image):
    # Single executable PT_LOAD segment of the standalone sBPFv3 writer.
    require(len(image) >= 120 and image[:6] == b"\x7fELF\x02\x01"
            and unpack_from("<HH", image, 16) == (3, 247)
            and unpack_from("<QQ", image, 24) == (1 << 32, 64)
            and unpack_from("<IHHH", image, 48) == (3, 64, 56, 1)
            and unpack_from("<IIQQQQQ", image, 64) ==
            (1, 1, 120, 1 << 32, 1 << 32, len(image)-120, len(image)-120)
            and len(image) % 8 == 0, "unsupported standalone ELF")
    return [(op, regs & 15, regs >> 4, off, imm)
            for op, regs, off, imm in iter_unpack("<BBhi", image[120:])]


def instruction(code, pc, op, dst=0, src=0, off=0, imm=0):
    """Match actual linked bytes. A None operand gets checked separately."""
    expected = (op, dst, src, off, imm)
    require(0 <= pc < len(code) and all(y is None or x == y
            for x, y in zip(code[pc], expected)), f"unexpected instruction at PC {pc}")
    return code[pc]


def account_base(code, pc, account, scratch=5):
    if account.reg is not None:
        require(6 <= account.reg <= 9, "invalid account register")
        return account.reg, pc
    require(account.slot is not None, "missing account pointer")
    instruction(code, pc, 0x79, scratch, 10, account.slot)
    return scratch, pc + 1


def bounds_exit(code, pc):
    fail = pc + 1 + code[pc][3]
    instruction(code, fail, 0xb7, imm=13)
    instruction(code, fail+1, 0x95)


def clear_site(code, account, pcs, compiler):
    start, end = pcs
    reg, i = account_base(code, start, account)
    instruction(code, i, 0x79, 3, reg, 80)
    _, _, _, jump, threshold = instruction(code, i+1, 0x15, 3, off=None, imm=None)
    require(i+2+jump == end, "empty clear must skip the call")
    subtract = instruction(code, i+2, 0x17, 3, imm=None)[4]
    instruction(code, i+3, 0xbf, 1, reg)
    displacement = instruction(code, i+4, 0x07, 1, imm=None)[4]
    instruction(code, i+5, 0xb7, 2)
    instruction(code, i+6, 0x85, imm=0x3770fb22)
    if end == i+8:
        instruction(code, i+7, 0x79, 0, 10, compiler.in_data)
    else:
        require(end == i+7, "unexpected clear length")
    prove_frame("clear", account.minimum, threshold, subtract, displacement)
    return i+6


@lru_cache(maxsize=128)
def prove_close(header, authority, credit, debit, data, length):
    """Lift the decoded u64 add, guard and four memory effects to integers."""
    import z3 as z

    limit = 1 << 64
    src, dst, n, m, witness = z.Ints("src dst n m witness")
    a, b = z.Ints("source_balance recipient_balance")
    old = z.Array("before", z.IntSort(), z.BitVecSort(8))
    end, other = src + 88 + n, dst + 88 + m
    domain = z.And(src >= 0, dst >= 0, n >= header, m >= 0, end < limit, other < limit,
                   z.Or(end <= dst, other <= src), 0 <= a, a < limit, 0 <= b, b < limit)
    total = (a + b) % limit
    overflow = total < b
    # The instruction matcher checks store widths, registers and payloads.
    # Quantify over a byte inside or outside each affected interval.
    prior = old[witness]
    changed = []
    for start, stop, lo, hi, byte in (
        (dst + credit, dst + credit + 8, dst + 72, dst + 80, z.BitVec("sum_byte", 8)),
        (src + debit, src + debit + 8, src + 72, src + 80, z.BitVecVal(0, 8)),
        (src + data, src + data + n, src + 88, end, z.BitVecVal(0, 8)),
        (src + length, src + length + 8, src + 80, src + 88, z.BitVecVal(0, 8)),
    ):
        inside = z.And(start <= witness, witness < stop)
        after = z.If(inside, byte, prior)
        changed.append(z.And(start == lo, stop == hi, 0 <= start, start < stop, stop < limit,
                             z.Implies(z.Or(witness < lo, witness >= hi), after == prior)))
        prior = after
    theorem = z.And(88 <= authority, authority + 32 <= 88 + n,
                    overflow == (a + b >= limit),
                    z.Implies(z.Not(overflow), z.And(total + 0 == a + b, *changed,
                              z.Implies(z.And(src + 72 <= witness, witness < end), prior == 0),
                              z.Implies(z.And(z.Or(witness < src+72, witness >= end),
                                              z.Or(witness < dst+72, witness >= dst+80)),
                                        prior == old[witness]))))
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(domain)
    for case in (overflow, z.Not(overflow)):
        require(solver.check(case) == z.sat, "missing close balance witness")
    require(solver.check(z.Not(theorem)) == z.unsat, "unproved account close frame")


def close_site(code, compiler, row, pcs, limit):
    """Check the actual linked words, including every guard and failure exit."""
    _, name, recipient, signer, authority = row
    accounts = compiler.p.accounts
    src, dst, auth = (accounts[k] for k in (name, recipient, signer))
    require(len({name, recipient, signer}) == 3 and "prefix" in src.flags
            and {"mut", "owned"} <= dst.flags and "signer" in auth.flags
            and not (dst.alias or auth.alias) and authority in src.fields
            and src.fields[authority][1] == "pubkey", "invalid close binding")
    offset = src.fields[authority][0]
    start, end = pcs
    x, i = account_base(code, start, src, 4)
    y, i = account_base(code, i, dst)

    def guard(at, op, status, rhs=0, imm=0):
        delta = instruction(code, at, op, 2, rhs, off=None, imm=imm)[3]
        fail = at + 1 + delta
        require(end <= fail and fail+1 < limit, "close exit outside handler")
        instruction(code, fail, 0xb7, imm=status)
        instruction(code, fail+1, 0x95)

    def equal_key(at, left, lo, right, ro):
        for k in range(0, 32, 8):
            instruction(code, at, 0x79, 2, left, lo+k)
            instruction(code, at+1, 0x79, 3, right, ro+k)
            guard(at+2, 0x5d, 9, rhs=3)
            at += 3
        return at

    instruction(code, i, 0x79, 1, 10, compiler.pid)
    i += 1
    for base in (x, y):
        instruction(code, i, 0x71, 2, base, 2)
        guard(i+1, 0x55, 4, imm=1)
        i = equal_key(i+2, base, 40, 1, 0)
    instruction(code, i, 0x79, 2, x, 80)
    guard(i+1, 0xa5, 6, imm=src.minimum)
    signed, i = account_base(code, i+2, auth)
    instruction(code, i, 0x71, 2, signed, 1)
    guard(i+1, 0x55, 3, imm=1)
    i = equal_key(i+2, x, offset, signed, 8)
    if signed == y == 5:
        y, i = account_base(code, i, dst)
    instruction(code, i, 0x79, 2, x, 72)
    instruction(code, i+1, 0x79, 3, y, 72)
    instruction(code, i+2, 0x0f, 2, 3)
    guard(i+3, 0xad, 11, rhs=3)
    credit = instruction(code, i+4, 0x7b, y, 2, off=None)[3]
    instruction(code, i+5, 0xb7, 2)
    debit = instruction(code, i+6, 0x7b, x, 2, off=None)[3]
    instruction(code, i+7, 0xbf, 1, x)
    data = instruction(code, i+8, 0x07, 1, imm=None)[4]
    instruction(code, i+9, 0x79, 3, x, 80)
    instruction(code, i+10, 0x85, imm=0x3770fb22)
    instruction(code, i+11, 0xb7, 2)
    x, j = account_base(code, i+12, src, 4)
    length = instruction(code, j, 0x7b, x, 2, off=None)[3]
    require(j+1 == end and end+1 < limit, "unexpected close length")
    instruction(code, end, 0xb7)
    instruction(code, end+1, 0x95)
    prove_close(src.minimum, offset, credit, debit, data, length)
    return dict(recipient=recipient, signer=signer, authority=authority, pc=i+10,
                stores=[i+4, i+6, j])


def check_close_binding(text, program, sites):
    """Reconstruct the requested authority and packed offset before lowering."""
    closed = [site for site in sites if site["kind"] == "close"]
    if not closed and "close_owned" not in text:
        return
    calls = [s.partition("#")[0].strip() for s in text.splitlines()
             if re.match(r"\s*close_owned\s*\(", s)]
    require(len(calls) == len(closed) <= 1, "missing or unexpected close")
    if not calls:
        return
    from .check_records import layout
    site, = closed
    call = ast.parse(calls[0], mode="eval").body
    require(isinstance(call, ast.Call) and len(call.args) == 4 and not call.keywords
            and all(isinstance(n, ast.Name) for n in call.args[:3]), "invalid close call")
    src, dst, signer, field = call.args
    require(isinstance(field, ast.Attribute) and isinstance(field.value, ast.Name)
            and site["account"] == src.id == field.value.id and site["recipient"] == dst.id
            and site["signer"] == signer.id and site["authority"] == field.attr,
            "incorrect source close binding")
    records, headers = {}, {}
    for raw in text.splitlines():
        parts = raw.partition("#")[0].split()
        if parts[:1] == ["record"]:
            records[parts[1]] = layout(parts[2:], records)
        elif parts[:1] == ["account"]:
            headers[parts[1]] = parts[2:]
    require({"mut", "owned", "prefix"} <= set(headers.get(src.id, ()))
            and {"mut", "owned"} <= set(headers.get(dst.id, ()))
            and "signer" in headers.get(signer.id, ()), "incorrect source close roles")
    fields, width = layout(headers[src.id], records)
    require(width == site["header"] and field.attr in fields and fields[field.attr].kind == "pubkey"
            and program.accounts[src.id].fields[field.attr] == (88 + fields[field.attr].offset, "pubkey"),
            "incorrect stored authority layout")


def scalar(code, lo, hi, protected):
    # The scalar's result is arbitrary. Disallow account writes, calls or
    # clobbers of the spill that carries the checked address across the RHS.
    preserves_r4 = True
    pc = lo
    while pc < hi:
        op, dst, _, off, _ = code[pc]
        if op in (0x73, 0x6b, 0x63, 0x7b):
            size = {0x73: 1, 0x6b: 2, 0x63: 4, 0x7b: 8}[op]
            require(dst == 10 and -4096 <= off <= -size and
                    all(off+size <= slot or slot+8 <= off for slot in protected),
                    f"unexpected scalar store at PC {pc}")
        elif op in BRANCHES:
            fail = pc+1+off
            if lo <= fail < hi:
                require(code[fail][0] != 0, "jump into scalar immediate")
            elif fail != hi:
                status = instruction(code, fail, 0xb7, imm=None)[4]
                require(status != 0, "unexpected scalar escape")
                instruction(code, fail+1, 0x95)
        else:
            require(op in (0x79, 0x71, 0x69, 0x61, 0xb7, 0xbf, 0x18)
                    or op & 0xf7 in (0x07, 0x17, 0x27, 0x37, 0x47, 0x57, 0x97, 0xa7),
                    f"unsupported scalar at PC {pc}")
            require(dst < 6, f"unexpected scalar register at PC {pc}")
            preserves_r4 &= dst != 4
            if op == 0x18:
                pc += 1
                require(pc < hi, "truncated scalar constant")
                instruction(code, pc, 0, imm=None)
        pc += 1
    return preserves_r4


@lru_cache(maxsize=256)
def prove_window(header, words, threshold, subtract, displacement, span):
    """Compare a single span guard to the original sequence of word bounds."""
    import z3 as z

    limit = 1 << 64
    base, length, offset, i, byte = z.Ints("base length offset i byte")
    end = base + 88 + length
    expected = base + 88 + header + offset
    start = base + displacement + offset
    within = offset + 8*words <= length - header
    write = z.And(length >= threshold, offset <= length - subtract)
    # If i > 0 the previous successful store ended at offset + 8i.
    # Thus computing the next offset cannot fail before its span check.
    reached = z.Or(i == 0, offset + 8*i <= length - header)
    domain = z.And(0 <= base, header <= length, end < limit, 0 <= offset, offset < limit,
                   0 <= i, i < words)
    theorem = z.And(write == within, z.Implies(length >= threshold, length >= subtract),
                    z.Implies(reached, offset + 8*i < limit),
                    z.Implies(write, z.And(start >= base + 88 + header, start + span <= end,
                              z.And(start <= byte, byte < start + span) ==
                              z.And(expected <= byte, byte < expected + 8*words))))
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(domain)
    require(solver.check(write) == z.sat and solver.check(z.Not(write)) == z.sat,
            "empty clear window domain")
    require(solver.check(z.Not(theorem)) == z.unsat, "unproved clear window")


def window_site(code, compiler, index, account, pcs, limit):
    """Recover the count from the original IR and the width from the ELF."""
    role, offset, _ = compiler.zero_windows[index]
    body = compiler.p.body
    first = index - (3 if isinstance(offset, ast.Name) else 2)
    require(first >= 0 and role is account and body[index+1][1] == ["done"], "invalid clear window")
    loop, stride = body[first][1], body[first+1][1]
    require(len(loop) == 7 and loop[0] == "for" and loop[2:6] == ["in", "0", ".", "."]
            and stride[0] == "let" and ast.unparse(stride[-1]) == f"{loop[1]} * 8",
            "invalid clear stride")
    words = int(loop[-1])
    name = stride[1]
    if isinstance(offset, ast.Name):
        add = body[first+2][1]
        require(add[0] == "let" and ast.unparse(add[-1]) == f"{offset.id} + {name}",
                "invalid clear offset")
        name = add[1]
    row = body[index][1]
    require(3 <= words <= 65535 and row[:-1] == ["__rbi_store64", "(", "tail", "(", account.name,
            ")", ",", name, ")", "="] and ast.unparse(row[-1]) == "0", "invalid clear effect")
    begin, arg, guard, end = pcs
    require(begin == arg and guard == arg+1, "unexpected clear offset expression")
    if isinstance(offset, ast.Constant):
        require(type(offset.value) is int and offset.value == 0, "invalid constant clear offset")
        instruction(code, arg, 0xb7, 2)
    elif offset.id in compiler.p.inputs:
        off, kind = compiler.p.inputs[offset.id]
        instruction(code, arg, {"u8": 0x71, "u64": 0x79}[kind], 2, 0, off)
    else:
        instruction(code, arg, 0x79, 2, 10, compiler.window_slots[index])
    reg, pc = account_base(code, guard, account)
    instruction(code, pc, 0x79, 3, reg, 80)
    threshold = instruction(code, pc+1, 0xa5, 3, off=None, imm=None)[4]
    subtract = instruction(code, pc+2, 0x17, 3, imm=None)[4]
    instruction(code, pc+3, 0x2d, 2, 3, off=None)
    for at in (pc+1, pc+3):
        fail = at + 1 + code[at][3]
        require(end <= fail and fail+1 < limit, "invalid clear exit")
        bounds_exit(code, at)
    dst = instruction(code, pc+4, 0xbf, None, reg)[1]
    instruction(code, pc+5, 0x0f, dst, 2)
    if dst == 4:
        instruction(code, pc+6, 0xb7, 2)
        stores = list(range(pc+7, end))
        require(len(stores) == words, "incomplete zero stores")
        displacement = code[pc+7][3]
        for i, at in enumerate(stores):
            instruction(code, at, 0x7b, 4, 2, displacement + i*8)
        span = len(stores)*8
    else:
        require(dst == 1 and end == pc+11, "unexpected zero-fill template")
        displacement = instruction(code, pc+6, 0x07, 1, imm=None)[4]
        instruction(code, pc+7, 0xb7, 2)
        span = instruction(code, pc+8, 0xb7, 3, imm=None)[4]
        instruction(code, pc+9, 0x85, imm=0x3770fb22)
        instruction(code, pc+10, 0x79, 0, 10, compiler.in_data)
        stores = [pc+9]
    prove_window(account.minimum, words, threshold, subtract, displacement, span)
    return dict(pc=stores[-1], stores=stores, words=words, span=span, guard=guard, memset=dst == 1)


def word_site(code, account, pcs, protected):
    start, arg, guard, rhs, reload_pc, end = pcs
    require(start == arg, "unexpected store prologue")
    scalar(code, arg, guard, protected)
    reg, i = account_base(code, guard, account)
    instruction(code, i, 0x79, 3, reg, 80)
    threshold = instruction(code, i+1, 0xa5, 3, off=None, imm=None)[4]
    bounds_exit(code, i+1)
    subtract = instruction(code, i+2, 0x17, 3, imm=None)[4]
    instruction(code, i+3, 0x2d, 2, 3, off=None)
    bounds_exit(code, i+3)
    # A spilled base may already be live in r5 after load forwarding.
    if account.reg is None and code[i+4][0] == 0x79:
        reg, j = account_base(code, i+4, account)
    else:
        j = i+4
    instruction(code, j, 0xbf, 4, reg)
    instruction(code, j+1, 0x0f, 4, 2)
    displacement = finish_store(code, j+2, rhs, reload_pc, end, protected)
    prove_frame("word", account.minimum, threshold, subtract, displacement)
    return end-1


def finish_store(code, save, rhs, reload_pc, end, protected, store_bytes=8):
    opcode = 0x73 if store_bytes == 1 else 0x7b
    if save == rhs:
        require(reload_pc == end-1 and scalar(code, rhs, reload_pc, protected),
                "lost live checked pointer")
        return instruction(code, end-1, opcode, 4, 2, off=None)[3]
    saved = instruction(code, save, 0x7b, 10, 4, off=None)[3]
    require(-4096 <= saved <= -8 and saved % 8 == 0 and saved not in protected
            and save+1 == rhs, "invalid pointer spill")
    preserved = scalar(code, rhs, reload_pc, protected | {saved})
    if reload_pc == end-2:
        instruction(code, reload_pc, 0x79, 4, 10, saved)
    else:
        require(reload_pc == end-1 and preserved, "lost checked pointer")
    return instruction(code, end-1, opcode, 4, 2, off=None)[3]


@lru_cache(maxsize=256)
def prove_offset(capacity, steps, width, store_bytes=8):
    """Check actual unsigned arithmetic against the region, including intermediates."""
    import z3 as z

    require(0 < capacity < 1 << 31 and 8 <= width < 1 << 31 and store_bytes in (1, 8),
            "invalid store domain")
    index = z.Int("index")
    current, maximum = index, capacity - 1
    obligations = []
    for op, immediate in steps:
        require(op in (0x07, 0x27) and 0 <= immediate < 1 << 31, "unsupported store arithmetic")
        current = current + immediate if op == 0x07 else current * immediate
        maximum = maximum + immediate if op == 0x07 else maximum * immediate
        obligations.append(current < 1 << 64)
    obligations.append(current + store_bytes <= width)
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(0 <= index, index < capacity, z.Not(z.And(*obligations)))
    require(solver.check() == z.unsat, "unproved store offset")
    return maximum


def store_proof(code, start, address, incoming, width, prior_stores=(), store_bytes=8):
    """Slice r2 backwards from the pointer addition, using only linked instructions."""
    need = 2  # register 2 or a negative, aligned private spill offset
    steps = []
    crossed = []
    for pc in range(address-1, start-1, -1):
        require(not incoming.get(pc+1), "alternate entry in store proof")
        op, dst, src, off, imm = code[pc]
        if op in BRANCHES:
            require(op != 5, "jump in store proof")
            failure = pc + 1 + off
            status = instruction(code, failure, 0xb7, imm=None)[4]
            require(0 < status < 1 << 31, "non-error branch in store proof")
            instruction(code, failure+1, 0x95)
            if op == 0x35 and dst == 2 and status == 13 and 0 < imm < 1 << 31:
                if need != 2:
                    require(pc > start and not incoming.get(pc), "unbound index spill")
                    instruction(code, pc-1, 0x79, 2, 10, need)
                steps.reverse()
                maximum = prove_offset(imm, tuple(steps), width, store_bytes)
                proof = dict(index_guard=pc, capacity=imm, max_offset=maximum, arithmetic=steps)
                if crossed:
                    proof["prior_stores"] = crossed[::-1]
                return proof
        elif op == 0x7b and pc in prior_stores:
            # An earlier verified fixed write is disjoint from private spills.
            require(need < 0 and (dst, src) == (4, 2), "expected a saved offset across a fixed store")
            crossed.append(pc)
        elif op == 0x7b:
            require(dst == 10 and -4096 <= off <= -8 and off % 8 == 0,
                    "interfering store in offset proof")
            if off == need:
                require(src == 2, "unbound store spill")
                need = 2
        elif op == 0:
            require(pc > start and code[pc-1][0] == 0x18, "unexpected store immediate")
        else:
            require(dst < 10 and (op in (0x79, 0x71, 0x69, 0x61, 0xb7, 0xbf, 0x18)
                    or op & 0xf7 in (0x07, 0x17, 0x27, 0x37, 0x47, 0x57, 0x97, 0xa7)),
                    "unsupported instruction in store proof")
            if dst != need:
                continue
            if op == 0x79 and src == 10:
                require(-4096 <= off <= -8 and off % 8 == 0, "invalid store reload")
                need = off
            else:
                require(op in (0x07, 0x27), "unbound store offset")
                steps.append((op, imm))
    raise ValueError("missing prior index guard")


def region_site(code, account, pcs, protected, row, handler_start, incoming, store_bounds, prior_stores):
    start, arg, guard, rhs, reload_pc, end = pcs
    field = expression(row[:row.index("=")]).args[0].attr
    off, kind = account.fields[field]
    require(kind.startswith("opaque") and account.size is not None, "expected fixed data")
    width = int(kind[6:])
    require(start == arg and 8 <= width and 88 <= off <= off + width <= 88 + account.size,
            "invalid region span")
    scalar(code, arg, guard, protected)
    result = dict(guard=guard, field=field, width=width, header=off-88)
    store_bytes = 1 if row[0] == "__rbi_store8" else 8
    if store_bytes == 1:
        result["store_bytes"] = 1
    if store_bounds and code[guard][0] != 0x25:
        # Prove that the original branch is unreachable at this PC. Reuse
        # the existing frame theorem with the original acceptance threshold.
        proof = store_proof(code, handler_start, guard, incoming, width, prior_stores, store_bytes)
        result.update(guard=None, address_pc=guard, proof=proof)
        threshold, address = width - store_bytes, guard
    else:
        threshold = instruction(code, guard, 0x25, 2, off=None, imm=None)[4]
        bounds_exit(code, guard)
        address = guard + 1
    reg, i = account_base(code, address, account)
    instruction(code, i, 0xbf, 4, reg)
    instruction(code, i+1, 0x0f, 4, 2)
    displacement = finish_store(code, i+2, rhs, reload_pc, end, protected, store_bytes)
    prove_frame("region", off-88, threshold, width, displacement, store_bytes)
    return dict(pc=end-1, **result)


def check_writes(text, optimize=True, *, compact_math=False, register_alloc=False, typed_ranges=False,
                 fixed_regions=False, reads=False, path_bounds=False, bounded_ratios=False):
    require(type(compact_math) is bool, "expected explicit compact arithmetic policy")
    blob = ir.encode(text)
    program = Program(blob)
    expected = [(idx, site) for idx, (_, row) in enumerate(program.body)
                if (site := target(row, fixed_regions)) is not None]
    require(expected, "no dynamic writes")
    if reads:
        from .check_reads import ReadCompiler, inspect_reads
        compiler = ReadCompiler(program, optimize)
    else:
        compiler = TracedCompiler(program, optimize)
    compiler.fixed_regions = fixed_regions
    compiler.compact_math = compact_math
    require(type(register_alloc) is bool, "expected explicit register policy")
    compiler.register_alloc = register_alloc
    require(type(typed_ranges) is bool, "expected explicit typed range policy")
    compiler.typed_ranges = typed_ranges
    require(type(path_bounds) is bool and (not path_bounds or optimize and typed_ranges and program.checked_integers),
            "path bounds require optimized checked integers with typed ranges")
    require(type(bounded_ratios) is bool and (not bounded_ratios or path_bounds),
            "bounded ratios require path bounds")
    compiler.path_bounds = path_bounds
    compiler.bounded_ratios = bounded_ratios
    compiler.ranges = []
    image, _ = compiler.build()
    code = decode(image)
    incoming = entrances(code)
    sites = inspect_sites(compiler, expected, code, incoming)
    check_close_binding(text, program, sites)
    report = dict(scope="standalone dynamic write frames", optimized=optimize,
                  ir_sha256=sha256(blob).hexdigest(), elf_sha256=sha256(image).hexdigest(),
                  sites=sites)
    if reads:
        report["scalar_reads"] = inspect_reads(compiler, code, incoming, start=0, size=len(code),
                                              retained=None)
    return report


def entrances(code):
    """Collect every direct edge in the whole image, including relative calls."""
    incoming = {}
    for pc, (op, _, src, off, imm) in enumerate(code):
        if op in BRANCHES:
            dest = pc + 1 + off
        elif op == 0x85 and src == 1:
            dest = pc + 1 + imm
        else:
            if op & 7 in (5, 6):
                require(op in (0x85, 0x95) and src == 0, f"unsupported control flow at PC {pc}")
            continue
        require(0 <= dest < len(code) and code[dest][0] != 0, f"invalid target at PC {pc}")
        incoming.setdefault(dest, []).append(pc)
    return incoming


def relocate_site(pcs, start, retained, previous, limit, incoming, kind):
    """Only contiguous machine words survive as a local proof after linking."""
    lo, hi = pcs[0], pcs[-1]
    require(0 <= lo < hi, f"empty {kind} interval")
    shift = start
    if retained is not None:
        first = retained.get(lo)
        require(first is not None and all(retained.get(i) == first + i - lo
                for i in range(lo, hi)), f"{kind} split during outlining")
        shift += first - lo
    pcs = [pc + shift for pc in pcs]
    require(previous <= pcs[0] < pcs[-1] <= limit, "site outside handler")
    for dest in range(pcs[0]+1, pcs[-1]):
        require(all(pcs[0] <= origin < pcs[-1] for origin in incoming.get(dest, ())),
                f"external jump into {kind} at PC {dest}")
    return pcs


def inspect_sites(compiler, expected, code, incoming, *, start=0, size=None, retained=None):
    """Apply the same local obligations to standalone or relocated instructions."""
    require([(i, site) for i, site, _ in compiler.ranges] == expected,
            "missing or reordered dynamic write")
    program = compiler.p
    limit = len(code) if size is None else start + size
    require(0 <= start < limit <= len(code), "invalid handler range")
    protected = {a.slot for a in program.accounts.values() if a.slot is not None}
    protected.update((compiler.in_data, compiler.pid))
    sites = []
    proven_stores = set()
    previous = start
    for index, (kind, name), marker in compiler.ranges:
        account = program.accounts[name]
        require({"owned", "mut"} <= account.flags and not account.alias, "unsupported account layout")
        if kind == "region":
            require(account.flags <= {"owned", "mut", "signer"}, "unsupported fixed layout")
        else:
            require(account.flags.intersection({"prefix", "grow"}) and
                    0 < account.minimum <= 32767-88, "unsupported account layout")
        window = kind == "word" and index in compiler.zero_windows
        count = 4 if window else 6 if kind in ("word", "region") else 2
        section = compiler.sections[marker:marker+count]
        pcs = [pc for label, pc in section if label == "frame boundary"]
        require(len(pcs) == count and pcs == sorted(pcs) and 0 <= pcs[0] < pcs[-1],
                "unexpected statement boundaries")
        pcs = relocate_site(pcs, start, retained, previous, limit, incoming, "write")
        previous = pcs[-1]
        line, row = program.body[index]
        if kind == "close":
            result = close_site(code, compiler, row, pcs, limit)
        elif window:
            result = window_site(code, compiler, index, account, pcs, limit)
        elif kind == "word":
            result = dict(pc=word_site(code, account, pcs, protected))
        elif kind == "region":
            result = region_site(code, account, pcs, protected, row, start, incoming,
                                 compiler.store_bounds and not compiler.outlining, proven_stores)
            if "proof" in result:
                proven_stores.add(result["pc"])
        else:
            require(kind == "clear", "unknown dynamic effect")
            result = dict(pc=clear_site(code, account, pcs, compiler))
        result.setdefault("header", account.minimum)
        sites.append(dict(kind=kind, account=name, ir_line=line, **result))
    return sites


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    parser.add_argument("--no-optimize", action="store_true")
    args = parser.parse_args()
    try:
        report = check_writes(source(args.program.resolve()), not args.no_optimize)
    except (ImportError, ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
