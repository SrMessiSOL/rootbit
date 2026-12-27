"""Match typed fixed fields to the complete set of their linked store bytes."""
from functools import lru_cache
import re

from .check_fixed_close import packed
from .check_reads import retained_base
from .check_writes import relocate_site, require


# Widths decoded independently of the assembler.
STORES = {0x73: 1, 0x6b: 2, 0x63: 4, 0x7b: 8}


@lru_cache(maxsize=256)
def prove_cover(size, offset, width, segments):
    """For any byte, the actual write mask equals the declared member mask."""
    import z3 as z
    require(size > 0 and width > 0 and 0 <= offset <= size-width
            and sum(n for _, n in segments) == width and all(n > 0 for _, n in segments),
            "incomplete fixed member")
    byte = z.Int("field_byte")
    actual = z.Or(*(z.And(lo <= byte, byte < lo+n) for lo, n in segments))
    expected = z.And(offset <= byte, byte < offset+width)
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(actual != expected)
    require(solver.check() == z.unsat, "fixed writes outside declared member")


def inspect_fields(source, typed, compiler, code, incoming, sites, *, start, size, retained):
    require(typed and typed.analysis.entry and not typed.analysis.fallback,
            "fixed writes require an exact typed entry")
    program = compiler.p
    entry = typed.analysis.entry
    writes = [s for s in entry.statements if s.op == "store" and "." in s.target]
    require(retained is None, "outlined fixed write inspection unsupported")
    records, layouts = {}, {}
    for raw in source.splitlines():
        parts = raw.partition("#")[0].split()
        if parts[:1] == ["record"]:
            records[parts[1]] = packed(parts[2:], records)
        elif parts[:1] == ["account"]:
            layouts[parts[1]] = packed(parts[2:], records)
    declarations = {d.prefix[1]: dict(d.fields) for d in typed.analysis.declarations
                    if d.prefix[0] == "account"}
    physical = [(line, row[0], row[2]) for line, row in program.body
                if len(row) >= 4 and row[1] == "." and row[3] == "="]
    sections = compiler.sections
    boundaries = {name: (pc, sections[i+1][1]) for i, (name, pc) in enumerate(sections[:-1])
                  if name.startswith("line ")}
    used = {s["pc"] for s in sites}
    cursor, previous, checked = 0, start, []
    for stmt in writes:
        name, field = stmt.target.split(".")
        account = program.accounts[name]
        members, extent = layouts[name]
        member = members[field]
        require({"owned", "mut"} <= account.flags <= {"owned", "mut", "prefix", "signer"}
                and not account.alias and extent == (account.size or account.minimum)
                and declarations[name].get(field) == member.kind
                and re.fullmatch("pubkey|[ui](8|16|32|64|128|256)", member.kind),
                "unexpected fixed field layout")
        # Packed 16/32-bit fields split into bytes. A key remains one
        # physical assignment but emits four separate machine stores.
        unit = 1 if member.size < 8 else 8
        pieces = 1 if member.kind == "pubkey" else member.size // unit
        pcs, segments = [], []
        for j in range(pieces):
            target = field if pieces == 1 else f"{field}__rbi_{j}"
            require(cursor < len(physical), "missing physical assignment")
            line, role, attr = physical[cursor]
            cursor += 1
            require((role, attr) == (name, target)
                    and account.fields[target][0] == 88+member.offset+j*unit,
                    "fixed assignment target drift")
            span = boundaries.get(f"line {line} {name}")
            require(span, "missing fixed member section")
            lo, hi = relocate_site(span, start, retained, previous, start+size, incoming, "fixed field")
            previous = hi
            stores = [pc for pc in range(lo, hi) if code[pc][0] in STORES and code[pc][1] != 10]
            require(len(stores) == (4 if member.kind == "pubkey" else 1), "fixed store count")
            for pc in stores:
                op, dst, src, off, imm = code[pc]
                base = account.reg
                if base is None:
                    if pc == stores[0]:
                        require(account.slot is not None and -4096 <= account.slot <= -8
                                and account.slot % 8 == 0, "invalid fixed pointer slot")
                        retained_base(code, incoming, start, pc, account.slot)
                    else:
                        # Subsequent key words reuse r5 across at most one
                        # read into r2, or reuse the zero constant.
                        require(pc - pcs[-1] in (1, 2) and
                                all(code[k][:2] == (0x79, 2) for k in range(pcs[-1]+1, pc))
                                and not any(incoming.get(k) for k in range(pcs[-1]+1, pc+1)),
                                "lost fixed key pointer")
                    base = 5
                else:
                    require(6 <= base <= 9, "invalid fixed account register")
                require(pc not in used and dst == base and src < 10 and imm == 0 and STORES[op] == unit
                        and off == 88+member.offset+len(pcs)*unit, "unexpected fixed store")
                used.add(pc)
                pcs.append(pc)
                segments.append((off-88, unit))
        prove_cover(extent, member.offset, member.size, tuple(segments))
        checked.append(dict(account=name, field=field, kind=member.kind, offset=member.offset,
                            width=member.size, pcs=pcs))
    require(cursor == len(physical), "undeclared physical assignment")
    actual = {pc for pc in range(start, start+size) if code[pc][0] in STORES and code[pc][1] != 10}
    require(actual == used, "unclaimed linked store")
    return checked
