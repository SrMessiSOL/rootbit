"""Match typed fixed fields to the complete set of their linked store bytes."""
import ast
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


MEMSET = (0x85, 0, 0, 0, 0x3770fb22)


def dynamic_effects(sites, code, start, end):
    """Consume inspect_sites results, including all words of a zero window."""
    used = set()
    for site in sites:
        clear = site["kind"] == "clear" or site.get("memset", False)
        pcs = site.get("stores", [site["pc"]])
        require(pcs and pcs[-1] == site["pc"] and (not clear or len(pcs) == 1),
                "unexpected dynamic write sites")
        for pc in pcs:
            require(start <= pc < end and pc not in used, "duplicate or displaced dynamic write")
            require(code[pc] == MEMSET if clear else code[pc][0] in STORES and code[pc][1] != 10,
                    "wrong dynamic write instruction")
            used.add(pc)
    return used


def scoped_writes(entry, program, passes):
    """Associate typed assignments with their lexical pass, including nested loops."""
    loops, active, count = [], None, 0
    for stmt in entry.statements:
        if stmt.op in ("for", "while", "group"):
            loops.append(active)
            if stmt.op == "group":
                require(active is None and count < len(passes), "missing verified group pass")
                active = passes[count]
                count += 1
                require(stmt.limit == active["capacity"]
                        and ast.unparse(stmt.value.node) == f"len({program.remaining[0]})",
                        "wrong typed group pass")
        elif stmt.op == "done":
            require(loops, "unexpected loop end")
            active = loops.pop()
        elif stmt.op == "store" and "." in stmt.target:
            member = stmt.target.split(".")[0] in program.group
            require(not member or active is not None, "fixed write outside group")
            yield stmt, active if member else None
    require(not loops and count == len(passes), "unmatched group pass")


def inspect_fields(source, typed, compiler, code, incoming, sites, *, start, size, retained, passes=()):
    require(typed and typed.analysis.entry and not typed.analysis.fallback,
            "fixed writes require an exact typed entry")
    program = compiler.p
    entry = typed.analysis.entry
    writes = scoped_writes(entry, program, passes)
    require(retained is None, "outlined fixed write inspection unsupported")
    records, layouts = {}, {}
    groups = []
    for raw in source.splitlines():
        parts = raw.partition("#")[0].split()
        if parts[:1] == ["record"]:
            records[parts[1]] = packed(parts[2:], records)
        elif parts[:1] == ["account"]:
            layouts[parts[1]] = packed(parts[2:], records)
            if parts[2:4] == ["remaining", "group"]:
                groups.append(tuple(parts[:7]))
    declarations = {d.prefix[1]: dict(d.fields) for d in typed.analysis.declarations
                    if d.prefix[0] == "account"}
    if passes:
        tail, cap, mode = program.remaining
        account, = program.group.values()
        prefix = ("account", tail, "remaining", "group", str(cap), account.name, "owned")
        require(mode == "owned_group" and groups == [prefix]
                and sum(d.prefix == prefix for d in typed.analysis.declarations) == 1
                and account.name not in program.accounts and account.flags == {"owned", "mut"}
                and account.reg is None and account.size == layouts[tail][1]
                and all((p["account"], p["size"], p["capacity"]) == (account.name, account.size, cap)
                        for p in passes), "unexpected group field layout")
    physical = [(line, row[0], row[2]) for line, row in program.body
                if len(row) >= 4 and row[1] == "." and row[3] == "="]
    sections = compiler.sections
    boundaries = {name: (pc, sections[i+1][1]) for i, (name, pc) in enumerate(sections[:-1])
                  if name.startswith("line ")}
    used = dynamic_effects(sites, code, start, start+size)
    cursor, previous, checked = 0, start, []
    for stmt, scope in writes:
        name, field = stmt.target.split(".")
        account = program.group[name] if scope else program.accounts[name]
        role_name = tail if scope else name
        members, extent = layouts[role_name]
        member = members[field]
        require({"owned", "mut"} <= account.flags <= {"owned", "mut", "prefix", "signer"}
                and not account.alias and extent == (account.size or account.minimum)
                and declarations[role_name].get(field) == member.kind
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
            if scope:
                require(scope["binding"] < lo and hi <= scope["latch"], "wrong group write pass")
            previous = hi
            stores = [pc for pc in range(lo, hi) if code[pc][0] in STORES and code[pc][1] != 10]
            require(len(stores) == (4 if member.kind == "pubkey" else 1), "fixed store count")
            for pc in stores:
                op, dst, src, off, imm = code[pc]
                base = account.reg
                if base is None:
                    base = code[stores[0]][1] if scope else 5
                    require(4 <= base <= 9, "invalid group base register")
                    if pc == stores[0]:
                        require(account.slot is not None and -4096 <= account.slot <= -8
                                and account.slot % 8 == 0, "invalid fixed pointer slot")
                        first = scope["binding"]+1 if scope else start
                        retained_base(code, incoming, first, pc, account.slot, reg=base)
                    else:
                        # Subsequent key words reuse the base across at most one
                        # read into r2, or reuse the zero constant.
                        require(pc - pcs[-1] in (1, 2) and
                                all(code[k][:2] == (0x79, 2) for k in range(pcs[-1]+1, pc))
                                and not any(incoming.get(k) for k in range(pcs[-1]+1, pc+1)),
                                "lost fixed key pointer")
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
        if scope:
            checked[-1].update(group=tail, binding=scope["binding"])
    require(cursor == len(physical), "undeclared physical assignment")
    actual = {pc for pc in range(start, start+size)
              if code[pc] == MEMSET or code[pc][0] in STORES and code[pc][1] != 10}
    require(actual == used, "unclaimed linked store")
    return checked
