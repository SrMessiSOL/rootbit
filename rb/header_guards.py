"""Lift a checked prefix of fixed-role guards into decode-first entry."""
import ast

from .checked_wide import extents
from .language import check


def writable_boundary(program, typed):
    """Permit only fixed ordinary accounts and a straight-line decoding prefix."""
    check(typed and typed.analysis.entry and not typed.analysis.fallback,
          "writable constraints require a checked entry")
    roles = list(program.accounts.values())
    check(not program.remaining and not program.pdas and any("mut" in a.flags for a in roles)
          and all(not (a.alias or a.interface or a.pinned)
                  and a.flags <= {"owned", "mut", "signer"} for a in roles),
          "expected ordinary roles for writable constraints")
    prefix = typed.guard_prefix
    check(prefix, "expected leading read-only guards")
    check(len(prefix) < len(program.body) and prefix[-1].startswith("require "),
          "missing writable constraint boundary")
    # Verify that the straight-line prefix survived subsequent lowering.
    # A source guard can expand to multiple requires, even before its result.
    for line, (_, row) in zip(prefix, program.body):
        if line.startswith("require "):
            expr, sep, error = line[8:].partition(" else ")
            check(row[0] == "require" and row[2:] == (["else", error] if sep else []),
                  "mismatched writable guard")
            actual = row[1]
        else:
            head, sep, expr = line.partition(" = ")
            check(head.startswith("let __rbi_") and sep and len(row) == 4 and row[:3] == [*head.split(), "="],
                  "unexpected operation before writable constraints")
            actual = row[3]
        check(ast.dump(actual) == ast.dump(ast.parse(expr, mode="eval").body),
              "mismatched writable guard expression")
    return len(prefix) - 1


def prepare(program, typed, count):
    from .typed_ranges import comparison, literal

    check(typed and typed.analysis.entry and not typed.analysis.fallback, "header guards require a checked entry")
    roles = list(program.accounts.values())
    token_create = any(s.op == "create_pda" and len(s.value.node.args) == 6
                       for s in typed.analysis.entry.statements)
    check(roles and "owned" in roles[0].flags and roles[0].size is not None
          and not program.remaining and all((token_create or a.target is None)
          and not (a.alias or a.interface or a.pinned)
          and a.flags <= {"owned", "mut", "signer"} for a in roles), "expected ordinary header roles")
    first = roles[0]
    statements = typed.analysis.entry.statements
    check(type(count) is int and 1 <= count <= len(statements), "invalid header guard count")
    body = program.body
    check(body[0][1][:3] == ["let", "__rbi_marker", "="], "missing checked marker")
    uses = extents(body)
    index, rules = 1, []
    for s in statements[:count]:
        check(s.op == "require" and s.error and comparison(s.value.node), "expected leading header guard")
        check(s.error.isdigit() and 16 <= int(s.error) <= 0x7fffffff, "expected else ERROR (16..2147483647)")
        test = s.value.node
        left, right = test.left, test.comparators[0]
        kind = s.value.children[0].kind
        check(isinstance(left, ast.Attribute) and isinstance(left.value, ast.Name)
              and left.value.id == first.name and literal(right) and right.value < 1 << 31
              and kind in ("u8", "u16", "u32", "u64") and isinstance(test.ops[0], (ast.Eq, ast.NotEq)),
              "expected unsigned header field comparison")
        width = int(kind[1:]) // 8
        if left.attr == "lamports":
            offset = 72
            check(kind == "u64", "invalid header balance")
        elif width in (1, 8):
            offset, actual = first.lookup(left.attr)
            check(actual == kind and offset >= 88 and offset + width <= 88 + first.size,
                  "invalid header field")
        else:
            # Verify the complete little-endian byte reconstruction. It
            # cannot overflow a u64. No other consumer may use its temp.
            names = [f"{left.attr}__rbi_{i}" for i in range(width)]
            offset = first.lookup(names[0])[0]
            check(offset >= 88 and offset + width <= 88 + first.size and all(
                first.lookup(n) == (offset+i, "u8") for i, n in enumerate(names)), "invalid packed field")
            rebuilt = ast.parse(" + ".join(f"{first.name}.{n} * {1 << (8*i)}"
                                           for i, n in enumerate(names)), mode="eval").body
            row = body[index][1]
            check(len(row) == 4 and row[0] == "let" and row[2] == "=" and row[1].startswith("__rbi_")
                  and uses.get(row[1]) == [index, index+1] and ast.dump(row[-1]) == ast.dump(rebuilt),
                  "unexpected packed header expression")
            left = ast.Name(row[1], ast.Load())
            index += 1
        row = body[index][1]
        expected = ast.Compare(left, test.ops, [right])
        check(row[0] == "require" and row[2:] == ["else", s.error]
              and ast.dump(row[1]) == ast.dump(expected), "mismatched header guard")
        rules.append((offset, width, "!=" if isinstance(test.ops[0], ast.Eq) else "==", right.value, s.error))
        index += 1
    return rules, range(1, index)


def emit(c, account):
    # On the first full, fixed owned record only the non-returning size
    # error block may have used r3/r5. On success both dispatch arguments
    # are intact. No input payload is touched until its exact width passes.
    c.mov(4, 3)
    c.alu("+", 4, 5, reg=True)
    c.compare_keys((1, 40), (4, 8), c.error(c.abi_errors.get("owner."+account.name, 9)))
    emit_fields(c, 1)


def emit_fields(c, base):
    for offset, width, op, value, error in c.header_rules:
        c.load(2, base, offset, width)
        c.check(op, 2, value, c.abi_errors.get("custom."+error, int(error)))
