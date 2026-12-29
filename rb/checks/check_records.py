"""Prove local byte changes of typed assignments to checked record views."""

import argparse
import ast
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

from rb import ir
from rb.project import source
from .check_writes import check_writes, require, target


@dataclass(frozen=True)
class Field:
    kind: str
    offset: int
    size: int


@dataclass(frozen=True)
class View:
    account: str
    header: int
    record: str
    stride: int
    index: str
    line: int
    region: str | None = None
    width: int | None = None

    @property
    def destination(self):
        return f"{self.account}.{self.region}" if self.region else f"tail({self.account})"

    @property
    def capacity(self):
        return self.width // self.stride


def layout(items, records):
    """Recompute packed positions independently of rb.record_views.Loan."""
    fields = {}
    width = 0
    for item in items:
        if item.startswith("..."):
            group = records[item[3:]][0].items()
        elif ":" in item:
            name, kind = item.split(":")
            if kind == "pubkey":
                size = 32
            elif kind.startswith("opaque"):
                size = int(kind[6:])
            else:
                require(re.fullmatch(r"[ui](8|16|32|64|128|256)", kind), "unknown field")
                size = int(kind[1:]) // 8
            group = [(name, Field(kind, 0, size))]
        else:
            continue
        for name, field in group:
            require(name not in fields, "duplicate field")
            fields[name] = Field(field.kind, width, field.size)
            width += field.size
    return fields, width


def assignments(text, *, fixed_regions=False):
    records, headers, active = {}, {}, {}
    stack = []
    for line, raw in enumerate(text.splitlines(), 1):
        row = raw.partition("#")[0].strip()
        words = row.split()
        if not words:
            continue
        if words[0] == "record":
            records[words[1]] = layout(words[2:], records)
        elif words[0] == "account":
            headers[words[1]] = words[2:]
        elif words[0] == "view":
            match = re.fullmatch(
                r"view\s+mut\s+(\w+)\s*=\s*(?:tail\s*\(\s*(\w+)\s*\)|(\w+)\.(\w+))"
                r"\[(.+)\]\s+as\s+(\w+)", row)
            if not match or (match[4] and not fixed_regions):
                stack.append(None)
                continue
            name, suffix, root, region, index, record = match.groups()
            account = suffix or root
            fields, header = layout(headers[account], records)
            stride = records[record][1]
            width = None
            if region:
                member = fields.get(region)
                require(member and member.kind.startswith("opaque") and stride >= 8
                        and member.size >= stride and member.size % stride == 0,
                        "expected whole records in a fixed region")
                header, width = member.offset, member.size
            stack.append(name)
            active[name] = View(account, header, record, stride, index.strip(), line, region, width)
        elif words[0] == "endview":
            name = stack.pop()
            if name is not None:
                del active[name]
        elif active:
            write = re.fullmatch(r"(\w+)\s*\.\s*(\w+)\s*=(?!=)\s*(.+)", row)
            if write and write[1] in active:
                view = active[write[1]]
                yield line, view, write[2], records[view.record][0][write[2]]


def needs_fixed_reads(text):
    """Only a narrow fixed member depends on the previous word in its field."""
    return any(view.region and field.size < 8
               for _, view, _, field in assignments(text, fixed_regions=True))


def match_tree(node, expected):
    require(ast.dump(node) == ast.dump(ast.parse(expected, mode="eval").body),
            f"unexpected expansion of {expected}")


def prove(z, given, claim):
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(given)
    require(solver.check() == z.sat, "empty or unknown record domain")
    solver.add(z.simplify(z.Not(claim)))
    result = solver.check()
    if result != z.unsat:
        why = solver.model() if result == z.sat else solver.reason_unknown()
        raise ValueError(f"unproved record frame ({why})")


@lru_cache(maxsize=256)
def prove_range(header, stride, start, size, width=None):
    """A selected window cannot touch another record, even on the last index."""
    import z3 as z
    index, length, byte = z.Ints("index length byte")
    body = length - header
    valid = z.And(length >= header, length < 2**64, index >= 0, index < 2**64,
                  body % stride == 0, index < body / stride)
    if width is not None:
        # The exclusive end is that of the field, even if the account has a footer.
        valid = z.And(valid, length == header + width)
    record = header + index * stride
    lo, hi = record + start, record + start + size
    prove(z, valid, z.And(header <= record, record <= lo, lo < hi,
                          hi <= record + stride, record + stride <= length,
                          z.Implies(z.Or(byte < record, byte >= record + stride),
                                    z.Or(byte < lo, byte >= hi))))


def guards(view, statements, positions):
    """Check the effective guard order and captured location in typed lowering."""
    tmp = f"rbpackedtmp{view.line}"
    if view.region and tmp+"index" not in positions:
        require(re.fullmatch(r"0|[1-9][0-9]{0,9}", view.index)
                and int(view.index) < view.capacity, "missing fixed record guard")
        return int(view.index) * view.stride
    require(tmp+"index" in positions, "missing record index")
    pos = positions[tmp+"index"]
    checks = [("let", tmp+"index", view.index)]
    if view.region:
        capacity = view.capacity
    else:
        checks.extend([("let", tmp+"bytes", f"data_len({view.account}) - {view.header}"),
                       ("require", "", f"{tmp}bytes % {view.stride} == 0")])
        capacity = f"{tmp}bytes / {view.stride}"
    checks.extend([("require", "", f"{tmp}index < {capacity}"),
                   ("let", tmp, f"{tmp}index * {view.stride}")])
    require(pos + len(checks) <= len(statements), "truncated record guards")
    for i, (op, target, expr) in enumerate(checks, pos):
        stmt = statements[i]
        require((stmt.op, stmt.target) == (op, target) and not stmt.error, "missing record guards")
        match_tree(stmt.value.node, expr)
    return tmp


def payload(expr, values, z, conditions):
    """Interpret the actual typed integer tree with explicit range checks."""
    node = expr.node
    if isinstance(node, ast.Name):
        require(node.id in values, "unexpected payload operand")
        result = values[node.id]
    elif isinstance(node, ast.Constant):
        require(type(node.value) is int and 0 <= node.value < 2**128, "invalid constant")
        result = z.BitVecVal(node.value, 256)
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "u64":
        (child,) = expr.children
        result = payload(child, values, z, conditions)
    else:
        require(isinstance(node, ast.BinOp), "unexpected payload expression")
        a, b = (payload(c, values, z, conditions) for c in expr.children)
        if isinstance(node.op, ast.Add):
            # Merge terms must be disjoint for every input. Under this
            # separately proved condition addition is exactly bitwise OR.
            conditions.append((a & b) == 0)
            result = a | b
        elif isinstance(node.op, ast.Sub):
            # A retained suffix is x - (x mod 2^k). Check that the second
            # operand is a subset of the first, so no bit can borrow.
            conditions.append((a & b) == b)
            result = a & ~b
        elif isinstance(node.op, ast.Mult):
            require(isinstance(node.right, ast.Constant) and node.right.value > 0
                    and node.right.value & (node.right.value-1) == 0,
                    "expected a power-of-two scale")
            result = a << (node.right.value.bit_length()-1)
        elif isinstance(node.op, (ast.Mod, ast.Div)):
            require(isinstance(node.right, ast.Constant) and node.right.value > 0,
                    "expected a positive constant divisor")
            divisor = node.right.value
            require(divisor & (divisor-1) == 0, "expected power-of-two split")
            result = (a & (divisor-1) if isinstance(node.op, ast.Mod)
                      else z.LShR(a, divisor.bit_length()-1))
        else:
            raise ValueError("unknown payload operation")
    require(expr.kind in {"u8", "u16", "u32", "u64", "u128"}, "invalid unsigned payload")
    conditions.append(z.ULT(result, 1 << int(expr.kind[1:])))
    return z.simplify(result)


def prove_payload(field, tmp, stores, start):
    """Compare the merge or limb expression with a byte-by-byte replacement."""
    import z3 as z
    old = z.BitVec("old", 8 * max(field.size, 8))
    new = z.BitVec("new", 8 * field.size)
    if field.kind == "i128":
        signed = z.SignExt(128, new)
        bits = signed & (2**128 - 1)
        values = {tmp+"bits": bits}
    else:
        values = {tmp: z.ZeroExt(256-new.size(), new)}
    if field.size < 8:
        values[tmp+"word"] = z.ZeroExt(192, old)
    checks = []
    current = old
    for i, stmt in enumerate(stores):
        _, value = stmt.value.children
        part = payload(value, values, z, checks)
        word = z.Extract(63, 0, part)
        if field.size == 16:
            if i == 0:
                current = z.Concat(z.Extract(127, 64, old), word)
            else:
                current = z.Concat(word, z.Extract(63, 0, current))
        else:
            current = word
        for byte in range(current.size() // 8):
            member = start + byte - field.offset
            expected = (z.Extract(8*member+7, 8*member, new)
                        if 0 <= member < min(field.size, (i+1)*8)
                        else z.Extract(8*byte+7, 8*byte, old))
            checks.append(z.Extract(8*byte+7, 8*byte, current) == expected)
    prove(z, True, z.And(*checks))


def displacement(node, base, position):
    require(isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add)
            and ((isinstance(node.left, ast.Name) and node.left.id == base)
                 or (isinstance(node.left, ast.Constant) and type(node.left.value) is int
                     and node.left.value == base))
            and isinstance(node.right, ast.Constant) and type(node.right.value) is int
            and node.right.value == position, "wrong record displacement")


def typed_field(statements, index, line, view, field, position):
    tmp = f"rbpackedtmp{line}"
    require(tmp in index and (isinstance(position, int) or position in index), "missing field capture")
    slot = index[tmp]
    require((isinstance(position, int) or slot > index[position])
            and statements[slot].value.kind == field.kind,
            "wrong field capture")
    cursor = slot + 1
    if cursor < len(statements) and statements[cursor].op == "store8":
        # No merge expression or old-word load is needed. Bind the entire
        # byte to the captured u8 and prove the exact one-byte window.
        stmt = statements[cursor]
        require(view.region and field.kind == "u8" and field.size == 1
                and stmt.target == view.destination, "wrong byte member")
        address, value = stmt.value.children
        require(value.kind == "u8", "expected checked byte value")
        match_tree(value.node, tmp)
        displacement(address.node, position, field.offset)
        prove_range(view.header, view.stride, field.offset, 1, view.width)
        return field.offset, range(cursor, cursor+1)
    start = min(field.offset, view.stride-8)
    if field.size < 8 or field.kind == "i128":
        require(cursor < len(statements), "missing packed temporary")
        stmt = statements[cursor]
        if field.size < 8:
            var = tmp + "word"
            offset = view.header + start
            address = position + offset if isinstance(position, int) else f"{position} + {offset}"
            expr = f"load64({view.account}, {address})"
        else:
            var = tmp + "bits"
            expr = f"__rbi_view_write_i128({tmp})"
        require(stmt.op == "let" and stmt.target == var, "missing packed temporary")
        match_tree(stmt.value.node, expr)
        cursor += 1
    count = 2 if field.size == 16 else 1
    require(cursor + count <= len(statements), "incomplete wide assignment")
    stores = statements[cursor:cursor+count]
    for i, stmt in enumerate(stores):
        require(stmt.op == "store64" and stmt.target == view.destination,
                "wrong record destination")
        displacement(stmt.value.children[0].node, position, start+8*i)
    prove_range(view.header, view.stride, start, max(8, field.size), view.width)
    prove_payload(field, tmp, stores, start)
    return start, range(cursor, cursor+count)


def physical_fields(program, frames, statements, fixed_regions):
    """Align typed effects with decoded IR definitions and checked ELF sites."""
    from rb.language import expression
    typed = [n for n, stmt in enumerate(statements) if stmt.op in ("zero_tail", "close_owned")
             or (stmt.op in ("store64", "store8") and (fixed_regions or stmt.target.startswith("tail(")))]
    physical = [(i, line, row) for i, (line, row) in enumerate(program.body)
                if target(row, fixed_regions) is not None]
    require(len(typed) == len(physical) == len(frames), "missing dynamic writes")
    mapping = {}
    for k, (n, (i, line, row), site) in enumerate(zip(typed, physical, frames)):
        stmt = statements[n]
        require(line == site["ir_line"], "incorrect physical location")
        if stmt.op == "close_owned":
            src, dst, signer, field = stmt.value.node.args
            require(site["kind"] == "close" and site["account"] == src.id == field.value.id
                    and site["recipient"] == dst.id and site["signer"] == signer.id
                    and site["authority"] == field.attr, "incorrect close binding")
            continue
        if stmt.op == "zero_tail":
            require(site["kind"] == "clear" and site["account"] == stmt.target,
                    "wrong clear account")
            continue
        lhs = expression(row[:row.index("=")])
        if site["kind"] == "region":
            size = 1 if stmt.op == "store8" else 8
            require(row[0] == f"__rbi_store{8 * size}" and site.get("store_bytes", 8) == size,
                    "incorrect physical store width")
            destination = f"{site['account']}.{site['field']}"
        else:
            require(site["kind"] == "word", "incorrect physical store")
            destination = f"tail({site['account']})"
        require(destination == stmt.target, "incorrect physical destination")
        match_tree(lhs.args[0], destination)
        previous_pc = frames[k-1]["pc"] if k else -1
        mapping[n] = (i, lhs.args[1], row[-1], site, previous_pc)
    return mapping


def fixed_guard(program, product, symbol, view):
    """Check the compact or three-way comparison of the same captured index."""
    body = program.body
    limit = view.capacity
    require(product >= 2, "missing physical index guard")
    check = body[product-1][1]
    require(len(check) == 2 and check[0] == "require", "missing physical index guard")
    guard = check[1]
    if isinstance(guard, ast.Compare) and isinstance(guard.left, ast.Name) and guard.left.id == symbol:
        match_tree(guard, f"{symbol} < {limit}")
        capture = product - 2
    else:
        require(product >= 10, "incomplete physical comparison")
        capture = product - 10
        rows = [row for _, row in body[capture+1:product]]
        require(len(rows[0]) == 4, "missing comparison flag")
        flag = rows[0][1]
        expected = [
            ["var", flag, "=", "1"], ["if", f"{symbol} < {limit}"],
            [flag, "=", "0"], ["else"], ["if", f"{symbol} > {limit}"],
            [flag, "=", "2"], ["end"], ["end"], ["require", f"{flag} < 1"],
        ]
        actual = [[ast.unparse(w) if isinstance(w, ast.AST) else w for w in row]
                  for row in rows]
        require(actual == expected, "wrong physical index guard")
    row = body[capture][1]
    require(row[:3] == ["let", symbol, "="], "wrong physical index capture")
    if view.index in program.inputs:
        match_tree(row[-1], view.index)


def physical_base(program, definitions, bases, view, at, position):
    """Find the unique captured product, or verify the literal byte position."""
    if isinstance(position, int):
        return position
    body = program.body
    expr = body[at][1][-1]
    require(isinstance(expr, ast.BinOp) and isinstance(expr.left, ast.Name),
            "missing record base")
    base = expr.left.id
    if view.line in bases:
        require(bases[view.line] == base, "different record base")
        return base
    require(base in definitions and definitions[base] < at, "unbound record base")
    capture = body[definitions[base]][1][-1]
    require(isinstance(capture, ast.Name) and capture.id in definitions, "expected captured record base")
    product_at = definitions[capture.id]
    product = body[product_at][1][-1]
    require(product_at < definitions[base] and isinstance(product, ast.BinOp)
            and isinstance(product.op, ast.Mult) and isinstance(product.left, ast.Name)
            and isinstance(product.right, ast.Constant) and product.right.value == view.stride,
            "wrong physical stride")
    if view.region:
        require(base not in bases.values() and product_at+1 == definitions[base],
                "unexpected fixed record capture")
        fixed_guard(program, product_at, product.left.id, view)
    bases[view.line] = base
    return base


def physical_field(program, definitions, mapping, bases, view, line, field, start, stores, typed,
                   position, reads):
    """Recognize offset, narrow merge and two-limb decomposition in physical IR."""
    body = program.body
    result = []
    read_pc = None
    for limb, n in enumerate(stores):
        pc, address, value, site, previous_pc = mapping[n]
        require(site["header"] == view.header and site["account"] == view.account,
                "record/account mismatch")
        if view.region:
            span = program.accounts[view.account].fields[view.region]
            require(site["kind"] == "region" and site["field"] == view.region
                    and site["width"] == view.width and span == (88+view.header, f"opaque{view.width}"),
                    "fixed record layout mismatch")
        require(isinstance(address, ast.Name) and isinstance(value, ast.Name),
                "unrecognized physical write")
        at = definitions[address.id]
        require(at < pc, "unbound physical address")
        expr = body[at][1][-1]
        base = physical_base(program, definitions, bases, view, at, position)
        displacement(expr, base, start + limb*8)
        if field.size == 16:
            if limb == 0:
                lo, hi = body[at-2][1][1], body[at-1][1][1]
            helper = "__rb17remlo" if limb == 0 else "__rb17quot"
            match_tree(body[definitions[value.id]][1][-1], f"{helper}({lo}, {hi}, 0, 1)")
        elif typed[n].op == "store8":
            require(view.region and field.kind == "u8" and at >= 1
                    and definitions[value.id] == at-1, "wrong physical byte")
        elif field.size == 8:
            require(definitions[value.id] == at-1, "wrong physical word")
        else:
            # In this template the RHS is captured first, then the old word
            # is read and bound before computing the checked address.
            count = 3 if isinstance(base, int) else 4
            require(at >= count, "missing narrow operands")
            prefix = [row for _, row in body[at-count:at]]
            require(all(row[0] == "let" for row in prefix), "missing narrow load")
            arg, load, word = prefix[0], prefix[-2], prefix[-1]
            if isinstance(base, int):
                pointer = base + view.header + start
            else:
                displacement(prefix[1][-1], base, view.header + start)
                pointer = prefix[1][1]
            match_tree(load[-1], f"load64({view.account}, {pointer})")
            match_tree(word[-1], load[1])
            if view.region:
                read = reads.get(body[at-2][0])
                require(read and read["account"] == view.account and read["width"] == 8
                        and previous_pc < read["pc"] < site.get("address_pc", site["guard"]),
                        "missing fixed record read")
                read_pc = read["pc"]
            tmp = f"rbpackedtmp{line}"

            def expand(node, depth=0):
                require(depth <= 10, "unexpected physical mask depth")
                if isinstance(node, ast.Name):
                    if node.id in (arg[1], word[1]):
                        return tmp if node.id == arg[1] else tmp+"word"
                    require(at < definitions[node.id] < pc, "unexpected payload capture")
                    return expand(body[definitions[node.id]][1][-1], depth+1)
                if isinstance(node, ast.Constant):
                    return str(node.value)
                ops = {ast.Mult: "*", ast.Mod: "%", ast.Sub: "-", ast.Add: "+"}
                require(isinstance(node, ast.BinOp) and type(node.op) in ops, "unknown mask")
                return f"({expand(node.left, depth+1)} {ops[type(node.op)]} {expand(node.right, depth+1)})"

            tree = ast.parse(expand(value), mode="eval").body
            expected = ast.unparse(typed[n].value.children[1].node).replace(f"u64({tmp})", tmp)
            match_tree(tree, expected)
        result.append(site["pc"])
    return result, read_pc


def check_records(text, optimize=True, *, compact_math=False, register_alloc=False, typed_ranges=False,
                  fixed_regions=False):
    blob, model = ir.encode_typed(text)
    frames = check_writes(text, optimize, compact_math=compact_math, register_alloc=register_alloc,
                          typed_ranges=typed_ranges, fixed_regions=fixed_regions,
                          reads=fixed_regions and needs_fixed_reads(text))
    return inspect_records(text, blob, model, frames, fixed_regions=fixed_regions)


def inspect_records(text, blob, model, frames, *, fixed_regions=False):
    """Match the actual typed entry against standalone or post-link write sites."""
    require(model and model.analysis and model.analysis.entry and not model.analysis.fallback,
            "record proofs require a complete typed entry")
    statements = model.analysis.entry.statements
    positions = {s.target: i for i, s in enumerate(statements) if s.op == "let"}
    plans = []
    last = -1
    for line, view, name, field in assignments(text, fixed_regions=fixed_regions):
        pos = guards(view, statements, positions)
        start, stores = typed_field(statements, positions, line, view, field, pos)
        require(last < stores.start, "reordered record assignment")
        last = stores.stop - 1
        plans.append((line, view, name, field, start, stores, pos))
    require(plans, "no dynamic record assignments")
    require(sha256(blob).hexdigest() == frames["ir_sha256"], "IR drift")
    from rb.language import Program
    program = Program(blob)
    mapping = physical_fields(program, frames["sites"], statements, fixed_regions)
    reads = {s["ir_line"]: s for s in frames.get("scalar_reads") or ()}
    definitions = {row[1]: i for i, (_, row) in enumerate(program.body) if row[0] == "let"}
    bases, checked, covered = {}, [], set()
    for line, view, name, field, start, stores, position in plans:
        pcs, read_pc = physical_field(program, definitions, mapping, bases, view, line,
                                      field, start, stores, statements, position, reads)
        item = dict(line=line, account=view.account, record=view.record, field=name,
                    offset=field.offset, kind=field.kind, stride=view.stride, pcs=pcs,
                    origin=view.header, index=view.index)
        if view.region:
            item.update(region=view.region, capacity=view.capacity, window=start, read_pc=read_pc)
        checked.append(item)
        covered.update(pcs)
    for n, (_, _, _, site, _) in mapping.items():
        if site["pc"] not in covered:
            require(statements[n].op != "store8"
                    and "rbpackedtmp" not in ast.unparse(statements[n].value.node),
                    "unmatched record store")
    return dict(scope="typed record frames" if fixed_regions else "typed dynamic record frames",
                optimized=frames["optimized"],
                ir_sha256=frames["ir_sha256"], elf_sha256=frames["elf_sha256"],
                assignments=checked,
                word_only=[s for s in frames["sites"] if s["pc"] not in covered])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    parser.add_argument("--no-optimize", action="store_true")
    parser.add_argument("--fixed-regions", action="store_true",
                        help="also check mutable views of fixed opaque fields and required reads")
    args = parser.parse_args()
    try:
        report = check_records(source(args.program.resolve()), not args.no_optimize,
                               fixed_regions=args.fixed_regions)
    except (ImportError, ValueError, KeyError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
