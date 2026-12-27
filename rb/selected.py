"""Local range witnesses and dead checked address expressions."""
import ast
from collections import Counter

from .record_bounds import Access, exact_length


def affine(expr, facts, count):
    """Nonnegative linear expression. Bound *each* intermediate before erasure."""
    if isinstance(expr, ast.Name):
        return facts.get(expr.id)
    if isinstance(expr, ast.Constant) and type(expr.value) is int and 0 <= expr.value < 1 << 64:
        return 0, expr.value
    if not isinstance(expr, ast.BinOp):
        return
    a, b = affine(expr.left, facts, count), affine(expr.right, facts, count)
    if a is None or b is None:
        return
    if isinstance(expr.op, ast.Add):
        s, off = a[0]+b[0], a[1]+b[1]
    elif isinstance(expr.op, ast.Mult) and not (a[0] and b[0]):
        s, off = a[0]*b[1]+a[1]*b[0], a[1]*b[1]
    else:
        return
    if max(s, off+s*(count-1)) < 1 << 64:
        return s, off


def selections(p, skipped, original):
    """One straight-line witness at a time. Do not export facts through joins."""
    widths = {"load8": 1, "load16": 2, "load32": 4, "load64": 8}
    if any(r[0] in ("invoke", "create_pda", "close_pda", "__rbi_close_owned", "close")
           for _, r in p.body):
        return {}
    uses, mutable, lengths = {}, set(), {}
    depth, witness = 0, None
    for pos, (_, row) in enumerate(p.body):
        if pos in skipped:
            continue
        head = row[0]
        if head == "var":
            mutable.add(row[1])
        if head in ("for", "while", "if", "end", "else", "done", "break", "continue"):
            depth += int(head in ("for", "while", "if")) - int(head in ("end", "done"))
            witness = None
            continue
        if head == "require":
            gate = exact_length(p.body, pos)
            if depth == 0 and gate:
                lengths[gate[0]] = gate[1], pos
            test = row[1]
            if (isinstance(test, ast.Compare) and len(test.ops) == 1
                    and isinstance(test.ops[0], ast.Lt) and isinstance(test.left, ast.Name)
                    and test.left.id in mutable and isinstance(test.comparators[0], ast.Constant)
                    and type(test.comparators[0].value) is int
                    and 1 < test.comparators[0].value <= 65535):
                witness = "guard"
                begin, name, count = pos, test.left.id, test.comparators[0].value
                facts = {name: (1, 0)}
        if witness and head == name:
            witness = None
        if witness and (head in ("__rbi_call", "validate_pda", "log64") or any(
                isinstance(n, ast.Call) and (not isinstance(n.func, ast.Name)
                or n.func.id not in (*widths, "key_matches", "data_len"))
                for token in row if isinstance(token, ast.AST) for n in ast.walk(token))):
            witness = None
        if head != "let" or len(row) != 4:
            continue
        expr = row[-1]
        if (original[pos][1] is row and isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Mod)
                and isinstance(expr.left, ast.Name) and expr.left.id in mutable
                and isinstance(expr.right, ast.Constant) and type(expr.right.value) is int
                and 1 < expr.right.value <= 65535):
            witness = "remainder"
            begin, name, count = pos, row[1], expr.right.value
            facts = {name: (1, 0)}
        elif witness:
            value = affine(expr, facts, count)
            if value is not None:
                facts[row[1]] = value
            if not (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
                    and expr.func.id in widths and len(expr.args) == 2
                    and all(isinstance(a, ast.Name) for a in expr.args)):
                continue
            base, index = (a.id for a in expr.args)
            acc = p.accounts.get(base)
            if (not acc or acc.alias or acc.flags - {"owned", "mut", "signer", "prefix"}
                    or index not in facts):
                continue
            stride, offset = facts[index]
            gate = None
            extent = acc.size if acc.size is not None else acc.minimum
            if "prefix" in acc.flags and base in lengths and lengths[base][0] > extent:
                extent, gate = lengths[base]
            end = offset+(count-1)*stride+widths[expr.func.id]
            if stride > 0 and end <= extent:
                uses[pos] = Access(begin, name, count, stride, offset, gate, witness)
    return uses


def forward_guard(c, pc):
    """A preceding store already leaves the selected value in r2."""
    if pc and len(c.insns) == pc+2 and pc not in c.labels.values():
        prev, load, test = c.insns[pc-1:]
        if (prev[:3] == (0x7b, 10, 2) and load[:4] == (0x79, 2, 10, prev[3])
                and test[:3] == (0x35, 2, 0)):
            c.insns.pop(pc)


def operands(words):
    for token in words:
        if isinstance(token, ast.AST):
            for n in ast.walk(token):
                if isinstance(n, ast.Name):
                    yield n.id
        elif isinstance(token, str) and token.isidentifier():
            yield token


def dead_addresses(body, sites):
    """Erase only single-definition address chains with no remaining consumers."""
    if not sites:
        return set()
    refs, definitions, candidates = Counter(), {}, {}
    for i, (_, words) in enumerate(body):
        if words[0] == "let":
            name = words[1]
            definitions[name] = (None if name in definitions else i)
            refs.update(operands(words[3:]))
        else:
            refs.update(operands(words))
    for i, spec in sites.items():
        words = body[i][1]
        if words[0] != "let":
            continue
        target = words[-1].args[1].id
        values = {spec.name: (1, 0)}
        chain = {}
        for j in range(spec.loop+1, i):
            row = body[j][1]
            if row[0] == "let" and definitions.get(row[1]) == j:
                value = affine(row[-1], values, spec.count)
                if value is not None and value[0] > 0:
                    values[row[1]] = value
                    chain[row[1]] = j
        if values.get(target) == (spec.stride, spec.offset):
            refs[target] -= 1
            needed = [target]
            while needed:
                operand = needed.pop()
                if operand in chain and operand not in candidates:
                    j = candidates[operand] = chain[operand]
                    needed.extend(operands(body[j][1][3:]))
    erased = set()
    for name, j in sorted(candidates.items(), key=lambda item: -item[1]):
        if not refs[name]:
            erased.add(j)
            refs.subtract(operands(body[j][1][3:]))
    return erased


def read(c, access, account, width):
    """Retain the base in r4 across private copies of the preceding result."""
    from .record_bounds import emit

    # Move only whole displacement windows into the register. Adjacent
    # members can share the pointer exactly when they use the same window.
    window = 32768 - 88
    bias = access.offset // window * window
    key = (account.name, access.origin, access.loop, access.name, access.stride, access.guard, bias)
    last = c.last_record
    if (last and key == last[0] and not c.outlining and not c.slot_reuse
            and not any(last[1] <= j <= len(c.insns) for j in c.labels.values())
            and all((op, d, s) in ((0x79, 2, 10), (0x7b, 10, 2)) and off != last[3]
                    for op, d, s, off, _, _ in c.insns[last[1]:])):
        c.record_reuse[c.body_index] = last[2]
        disp = 88 + access.offset
    else:
        disp = emit(c, access, account)
        if bias:
            c.alu("+", 4, bias)
    c.sections.append(("record field", len(c.insns)))
    c.load(2, 4, disp-bias, width)
    c.last_record = key, len(c.insns), c.body_index, c.locals[access.name][0]
