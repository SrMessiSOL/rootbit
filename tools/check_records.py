"""Prove local byte changes of typed assignments to checked runtime record views."""

import argparse
import ast
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rb import ir
from rb.project import source
from tools.check_writes import check_writes, require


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


def assignments(text):
    records, headers, active = {}, {}, {}
    stack = []
    for line, raw in enumerate(text.splitlines(), 1):
        row = raw.partition("#")[0].strip()
        words = row.split()
        if not words:
            continue
        if words[0] == "record":
            records[words[1]] = layout(words[2:], records)
        elif words[0] == "account" and {"prefix", "grow"}.intersection(words[2:]):
            headers[words[1]] = words[2:]
        elif words[0] == "view":
            match = re.fullmatch(
                r"view\s+mut\s+(\w+)\s*=\s*tail\s*\(\s*(\w+)\s*\)\[(.+)\]\s+as\s+(\w+)", row)
            stack.append(match[1] if match else None)
            if match:
                name, account, index, record = match.groups()
                header = layout(headers[account], records)[1]
                active[name] = View(account, header, record, records[record][1],
                                    index.strip(), line)
        elif words[0] == "endview":
            name = stack.pop()
            if name is not None:
                del active[name]
        elif active:
            write = re.fullmatch(r"(\w+)\s*\.\s*(\w+)\s*=(?!=)\s*(.+)", row)
            if write and write[1] in active:
                view = active[write[1]]
                yield line, view, write[2], records[view.record][0][write[2]]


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
def prove_range(header, stride, start, size):
    """A selected window cannot touch another record, even on the last index."""
    import z3 as z
    index, length, byte = z.Ints("index length byte")
    body = length - header
    valid = z.And(length >= header, length < 2**64, index >= 0, index < 2**64,
                  body % stride == 0, index < body / stride)
    record = header + index * stride
    lo, hi = record + start, record + start + size
    prove(z, valid, z.And(header <= record, record <= lo, lo < hi,
                          hi <= record + stride, record + stride <= length,
                          z.Implies(z.Or(byte < record, byte >= record + stride),
                                    z.Or(byte < lo, byte >= hi))))


def guards(view, statements, positions):
    """Check the effective guard order and captured location in typed lowering."""
    tmp = f"rbpackedtmp{view.line}"
    pos = positions[tmp + "index"]
    checks = (
        ("let", tmp+"index", view.index),
        ("let", tmp+"bytes", f"data_len({view.account}) - {view.header}"),
        ("require", "", f"{tmp}bytes % {view.stride} == 0"),
        ("require", "", f"{tmp}index < {tmp}bytes / {view.stride}"),
        ("let", tmp, f"{tmp}index * {view.stride}"),
    )
    for i, (op, target, expr) in enumerate(checks, pos):
        stmt = statements[i]
        require((stmt.op, stmt.target) == (op, target), "missing record guards")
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
            and isinstance(node.left, ast.Name) and node.left.id == base
            and isinstance(node.right, ast.Constant) and type(node.right.value) is int
            and node.right.value == position, "wrong record displacement")


def typed_field(statements, index, line, view, field, position):
    tmp = f"rbpackedtmp{line}"
    slot = index[tmp]
    require(slot > index[position] and statements[slot].value.kind == field.kind,
            "wrong field capture")
    cursor = slot + 1
    start = min(field.offset, view.stride-8)
    if field.size < 8 or field.kind == "i128":
        stmt = statements[cursor]
        if field.size < 8:
            var = tmp + "word"
            expr = f"load64({view.account}, {position} + {view.header + start})"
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
        require(stmt.op == "store64" and stmt.target == f"tail({view.account})",
                "wrong record destination")
        displacement(stmt.value.children[0].node, position, start+8*i)
    prove_range(view.header, view.stride, start, max(8, field.size))
    prove_payload(field, tmp, stores, start)
    return start, range(cursor, cursor+count)


def physical_fields(program, frames, statements):
    """Align typed effects with decoded IR definitions and checked ELF sites."""
    from rb.language import expression
    typed = [n for n, stmt in enumerate(statements) if stmt.op in ("zero_tail", "close_owned")
             or (stmt.op == "store64" and stmt.target.startswith("tail("))]
    physical = [(i, line, row) for i, (line, row) in enumerate(program.body)
                if ir.is_tail_store(row) or row[0] in ("__rbi_zero_tail", "__rbi_close_owned")]
    require(len(typed) == len(physical) == len(frames), "missing dynamic writes")
    mapping = {}
    for n, (i, line, row), site in zip(typed, physical, frames):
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
        require(site["kind"] == "word" and f"tail({site['account']})" == stmt.target,
                "incorrect physical destination")
        lhs = expression(row[:row.index("=")])
        mapping[n] = (i, lhs.args[1], row[-1], site)
    return mapping


def physical_field(body, definitions, mapping, bases, view, line, field, start, stores, typed):
    """Recognize offset, narrow merge and two-limb decomposition in physical IR."""
    result = []
    for limb, n in enumerate(stores):
        pc, address, value, site = mapping[n]
        require(site["header"] == view.header and site["account"] == view.account,
                "record/account mismatch")
        require(isinstance(address, ast.Name) and isinstance(value, ast.Name),
                "unrecognized physical write")
        at = definitions[address.id]
        require(at < pc, "unbound physical address")
        expr = body[at][1][-1]
        require(isinstance(expr, ast.BinOp) and isinstance(expr.left, ast.Name),
                "missing record base")
        base = bases.setdefault(view.line, expr.left.id)
        displacement(expr, base, start + limb*8)
        capture = body[definitions[base]][1][-1]
        require(isinstance(capture, ast.Name), "expected captured record base")
        product = body[definitions[capture.id]][1][-1]
        require(isinstance(product, ast.BinOp) and isinstance(product.op, ast.Mult)
                and isinstance(product.left, ast.Name)
                and isinstance(product.right, ast.Constant) and product.right.value == view.stride,
                "wrong physical stride")
        if field.size == 16:
            if limb == 0:
                lo, hi = body[at-2][1][1], body[at-1][1][1]
            helper = "__rb17remlo" if limb == 0 else "__rb17quot"
            match_tree(body[definitions[value.id]][1][-1], f"{helper}({lo}, {hi}, 0, 1)")
        elif field.size == 8:
            require(definitions[value.id] == at-1, "wrong physical word")
        else:
            # In this template the RHS is captured first, then the old word
            # is read and bound before computing the checked address.
            arg, pointer, load, word = [row for _, row in body[at-4:at]]
            require(all(row[0] == "let" for row in (arg, pointer, load, word)),
                    "missing narrow load")
            displacement(pointer[-1], base, view.header + start)
            match_tree(load[-1], f"load64({view.account}, {pointer[1]})")
            match_tree(word[-1], load[1])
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
    return result


def check_records(text, optimize=True, *, compact_math=False, register_alloc=False, typed_ranges=False):
    blob, model = ir.encode_typed(text)
    return inspect_records(text, blob, model, check_writes(
        text, optimize, compact_math=compact_math, register_alloc=register_alloc, typed_ranges=typed_ranges))


def inspect_records(text, blob, model, frames):
    """Match the actual typed entry against standalone or post-link write sites."""
    require(model and model.analysis and model.analysis.entry and not model.analysis.fallback,
            "record proofs require a complete typed entry")
    statements = model.analysis.entry.statements
    positions = {s.target: i for i, s in enumerate(statements) if s.op == "let"}
    plans = []
    last = -1
    for line, view, name, field in assignments(text):
        pos = guards(view, statements, positions)
        start, stores = typed_field(statements, positions, line, view, field, pos)
        require(last < stores.start, "reordered record assignment")
        last = stores.stop - 1
        plans.append((line, view, name, field, start, stores))
    require(plans, "no dynamic record assignments")
    require(sha256(blob).hexdigest() == frames["ir_sha256"], "IR drift")
    from rb.language import Program
    program = Program(blob)
    mapping = physical_fields(program, frames["sites"], statements)
    definitions = {row[1]: i for i, (_, row) in enumerate(program.body) if row[0] == "let"}
    bases, checked, covered = {}, [], set()
    for line, view, name, field, start, stores in plans:
        pcs = physical_field(program.body, definitions, mapping, bases, view, line,
                             field, start, stores, statements)
        checked.append(dict(line=line, account=view.account, record=view.record, field=name,
                            offset=field.offset, kind=field.kind, stride=view.stride, pcs=pcs))
        covered.update(pcs)
    for n, (_, _, _, site) in mapping.items():
        if site["pc"] not in covered:
            require("rbpackedtmp" not in ast.unparse(statements[n].value.node),
                    "unmatched record store")
    return dict(scope="typed dynamic record frames", optimized=frames["optimized"],
                ir_sha256=frames["ir_sha256"], elf_sha256=frames["elf_sha256"],
                assignments=checked,
                word_only=[s for s in frames["sites"] if s["pc"] not in covered])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    parser.add_argument("--no-optimize", action="store_true")
    args = parser.parse_args()
    try:
        report = check_records(source(args.program.resolve()), not args.no_optimize)
    except (ImportError, ValueError, KeyError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
