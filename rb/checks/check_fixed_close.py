"""Check a typed fixed-record retirement in the linked image. See scale/CLOSE_EFFECTS.md."""

import ast
from dataclasses import dataclass
from functools import lru_cache
import re

from .check_records import layout
from .check_writes import account_base, instruction, relocate_site, require


@dataclass(frozen=True)
class Effect:
    source: str
    recipient: str
    field: str
    offset: int
    width: int
    public: bool
    signed: bool


def packed(items, records):
    """Fixed arrays occupy their packed span, never a scalar authority."""
    normalized = []
    for item in items:
        array = re.fullmatch(r"(\w+):(pubkey|[ui](8|16|32|64|128|256))\[(\d+)\]", item)
        if array:
            name, kind, bits, count = array.groups()
            size = 32 if kind == "pubkey" else int(bits) // 8
            item = f"{name}:opaque{size * int(count)}"
        normalized.append(item)
    return layout(normalized, records)


def declaration(source, typed, program):
    """Bind source roles and packed offsets independently of the lowering."""
    calls, records, accounts = [], {}, {}
    for raw in source.splitlines():
        line = raw.partition("#")[0].strip()
        parts = line.split()
        if parts[:1] == ["record"]:
            records[parts[1]] = packed(parts[2:], records)
        elif parts[:1] == ["account"]:
            accounts[parts[1]] = parts[2:]
        elif re.match(r"close\s*\(", line):
            call = ast.parse(line, mode="eval").body
            if isinstance(call, ast.Call) and len(call.args) == 3:
                calls.append(call)
    entry = typed.analysis.entry
    effects = [s.value.node for s in entry.statements if s.op == "close" and len(s.value.node.args) == 3]
    physical = [r[1] for _, r in program.body if r[0] == "close" and len(r[1].args) == 3]
    require(len(calls) == len(effects) == len(physical) == 1 and
            ast.dump(calls[0]) == ast.dump(effects[0]) == ast.dump(physical[0]),
            "fixed close binding differs from source")
    src, dst, field = calls[0].args
    public = isinstance(field, ast.Call)
    if public:
        require(isinstance(field.func, ast.Name) and field.func.id == "public_refund"
                and len(field.args) == 1 and not field.keywords, "unexpected refund policy")
        field = field.args[0]
    require(isinstance(src, ast.Name) and isinstance(dst, ast.Name) and src.id != dst.id
            and isinstance(field, ast.Attribute) and isinstance(field.value, ast.Name)
            and field.value.id == src.id and entry.writes == (src.id, dst.id)
            and {"mut", "owned"} <= set(accounts[src.id]) and "prefix" not in accounts[src.id]
            and "mut" in accounts[dst.id], "wrong fixed close roles")
    signed = "signer" in accounts[dst.id]
    require((signed or public) and signed == ("signer" in program.accounts[dst.id].flags),
            "wrong fixed close signature policy")
    fields, width = packed(accounts[src.id], records)
    role = program.accounts[src.id]
    require(32 <= width <= 4096 and role.size == width and field.attr in fields
            and fields[field.attr].kind == "pubkey", "wrong fixed close layout")
    offset = 88 + fields[field.attr].offset
    require(role.fields[field.attr] == (offset, "pubkey"), "wrong fixed close authority")
    return Effect(src.id, dst.id, field.attr, offset, width, public, signed)


@lru_cache(maxsize=256)
def prove(width, authority, credit, clears):
    """Compare the decoded stores to the write set at an arbitrary byte address."""
    import z3 as z

    limit = 1 << 64
    src, dst, length, a, b, at = z.Ints("src dst length debit balance address")
    old = z.Int("old_byte")
    key = z.Bool("all_four_words_equal")
    end, other = src + 88 + width, dst + 88 + length
    domain = z.And(0 <= src, 0 <= dst, length >= 0, end < limit, other < limit,
                   z.Or(end <= dst, other <= src), 0 <= a, a < limit, 0 <= b, b < limit,
                   0 <= at, at < limit, 0 <= old, old < 256)
    # Two unsigned operands require at most one wrap.
    total = z.If(a + b < limit, a + b, a + b - limit)
    overflow = total < b
    commit = z.And(key, z.Not(overflow))

    # Prove the frame for every byte projection, including little endian.
    # The exact opcode fixes the store width. Congruence relies on the
    # equality of both the full sum and the selected byte index.
    project = z.Function("byte_at", z.IntSort(), z.IntSort(), z.IntSort())

    def store_word(offset, value):
        return project(value, at - dst - offset)

    hit = z.And(dst + credit <= at, at < dst + credit + 8)
    actual = z.If(hit, store_word(credit, total), old)
    bounds = [88 <= authority, authority + 32 <= 88 + width,
              72 <= credit, credit + 8 <= 80]
    for offset, count in clears:
        bounds.extend([40 <= offset, count > 0, offset + count <= 88 + width])
        actual = z.If(z.And(src + offset <= at, at < src + offset + count), 0, actual)
    expected = z.If(z.And(src + 40 <= at, at < end), 0,
                    z.If(z.And(dst + 72 <= at, at < dst + 80), store_word(72, a+b), old))
    theorem = z.And(*bounds, overflow == (a+b >= limit),
                    z.Implies(commit, z.And(total == a+b, actual == expected)))
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(domain)
    for witness in (commit, z.And(key, overflow), z.Not(key)):
        require(solver.check(witness) == z.sat, "missing fixed close witness")
    result = solver.check(z.Not(theorem))
    require(result == z.unsat, f"unproved fixed close effect ({result})")


def inspect_close(source, typed, compiler, code, incoming, *, start, size, retained):
    """Decode the contiguous local effect, both failure paths and success suffix."""
    spec = declaration(source, typed, compiler.p)
    src, dst = (compiler.p.accounts[k] for k in (spec.source, spec.recipient))
    require(not src.alias and not dst.alias and (src.slot is None or src.slot != dst.slot),
            "aliased fixed close bases")
    sections = compiler.sections
    markers = [i for i, (name, _) in enumerate(sections) if name.endswith(" close")]
    require(len(markers) == 1, "expected one fixed close section")
    index, = markers
    tail, stop = sections[index+1]
    log = tail.endswith(" __rbi_log64")
    require((sections[index+2][0] if log else tail) == "returns", "nonterminal fixed close")
    success = sections[index+2][1] if log else stop
    limit = start + size
    begin, end, ret = relocate_site([sections[index][1], stop, success+2], start, retained,
                                    start, limit, incoming, "fixed close")
    x, pc = account_base(code, begin, src, 4)
    y, pc = account_base(code, pc, dst, 5)
    require(x != y, "identical close pointers")

    def guard(at, opcode, error):
        off = instruction(code, at, opcode, 2, 3, off=None)[3]
        fail = at + 1 + off
        require(ret <= fail and fail+1 < limit, "fixed close exit outside error suffix")
        instruction(code, fail, 0xb7, imm=error)
        instruction(code, fail+1, 0x95)

    for i in range(0, 32, 8):
        instruction(code, pc, 0x79, 2, x, spec.offset+i)
        instruction(code, pc+1, 0x79, 3, y, 8+i)
        guard(pc+2, 0x5d, 9)
        pc += 3
    instruction(code, pc, 0x79, 2, x, 72)
    instruction(code, pc+1, 0x79, 3, y, 72)
    instruction(code, pc+2, 0x0f, 2, 3)
    guard(pc+3, 0xad, 11)
    credit_pc = pc+4
    credit = instruction(code, credit_pc, 0x7b, y, 2, off=None)[3]
    instruction(code, pc+5, 0xb7, 2)
    pc += 6
    clears, stores = [], [credit_pc]
    memset = None
    if code[pc][0] == 0xbf:
        instruction(code, pc, 0xbf, 1, x)
        offset = instruction(code, pc+1, 0x07, 1, imm=None)[4]
        count = instruction(code, pc+2, 0xb7, 3, imm=None)[4]
        memset = pc+3
        instruction(code, memset, 0x85, imm=0x3770fb22)
        instruction(code, pc+4, 0xb7, 2)
        require((offset, count) == (88, spec.width), "wrong fixed close memset")
        clears.append((offset, count))
        x, pc = account_base(code, pc+5, src, 4)
    widths = {0x73: 1, 0x6b: 2, 0x63: 4, 0x7b: 8}
    while pc < end:
        op = code[pc][0]
        require(op in widths, "unexpected fixed close store")
        offset = instruction(code, pc, op, x, 2, off=None)[3]
        require(offset % widths[op] == 0, "unaligned fixed close store")
        clears.append((offset, widths[op]))
        stores.append(pc)
        pc += 1
    require(pc == end and sum(n for _, n in clears) == spec.width + 48, "wrong clear extent")
    if log:
        # The log can only populate argument registers, never write an account.
        while pc < ret-3:
            op, reg, base, off, _ = code[pc]
            require(1 <= reg <= 5 and (op == 0xb7 or op == 0x18 or
                    op == 0x79 and base == 10 and -4096 <= off <= -8),
                    "unexpected fixed close log argument")
            pc += 1
            if op == 0x18:
                instruction(code, pc, 0, imm=None)
                pc += 1
        instruction(code, pc, 0x85, imm=0x5c2a3178)
        pc += 1
    require(pc+2 == ret, "unexpected fixed close suffix")
    instruction(code, pc, 0xb7)
    instruction(code, pc+1, 0x95)
    prove(spec.width, spec.offset, credit, tuple(clears))
    return dict(account=spec.source, recipient=spec.recipient, authority=spec.field,
                public_refund=spec.public, recipient_signer=spec.signed,
                authority_offset=spec.offset, data_bytes=spec.width, start=begin, end=end,
                credit_pc=credit_pc, stores=stores, memset_pc=memset,
                zero_range=[40, 88+spec.width], credit_range=[72, 80])
