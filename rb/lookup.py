"""Bounded read-only lookup of program-owned accounts by a full public key."""
import ast
import re

from .language import Account, META, check, fields, ident
from .interfaces import advance
from .sbpf import FP


def analyze_lookup(analyzer, line, text, parse):
    from .semantics import Expr, Statement

    match = re.fullmatch(r"lookup (\w+) = (\w+\[.+\]) (as|size) (\w+) else (\d+)", text)
    check(match, "expected lookup name = accounts[key] as Record else code")
    name, selection, mode, layout, error = match.groups()
    roles, targets, _ = analyzer.context
    check(ident(name) not in analyzer.env and name not in roles and name not in targets
          and name not in analyzer.group, "lookup name already bound")
    check(16 <= int(error) < 2**31, "invalid lookup error")
    node = parse(selection)
    check(isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
          and node.value.id in roles and roles[node.value.id].remaining == "lookup",
          "expected a declared lookup list")
    probe, index = node.slice, None
    if isinstance(probe, ast.Attribute) and isinstance(probe.value, ast.Name):
        source = probe.value.id
        analyzer.key_operand(probe)
    else:
        check(isinstance(probe, ast.Call) and isinstance(probe.func, ast.Name)
              and probe.func.id == "load_key" and not probe.keywords and len(probe.args) == 2
              and isinstance(probe.args[0], ast.Name), "expected a stored key or load_key")
        source = probe.args[0].id
        index = analyzer.expr(probe.args[1], "u64")
    check(source in roles and not roles[source].remaining, "expected fixed key source")
    analyzer.check_data_read(source)
    schema = {k: t for k, (_, t) in META.items()}
    if mode == "as":
        record = analyzer.records.get(layout)
        widths = {"u8": 1, "u16": 2, "u32": 4, "u64": 8, "u128": 16, "pubkey": 32}
        check(record and all(k not in META and t in widths for k, t in record.items()),
              "expected flat unsigned lookup record")
        size = sum(widths[t] for t in record.values())
        schema.update(record)
    else:
        check(layout.isdecimal(), "expected constant lookup size")
        size, layout = int(layout), ""
    check(1 <= size <= 32767-88, "invalid lookup size")
    return Statement(line, "lookup", name, Expr(layout, node), error, size, index), schema


def parse_tail(c, capacity):
    """Walk ABI records to locate instruction data, without evaluating a lookup."""
    c.sections.append(("lookup tail", len(c.insns)))
    c.start_extra = c.reserve(8)
    c.store(FP, c.start_extra, 1)
    c.load(3, FP, c.extra)
    loop, duplicate, step, end = [c.label() for _ in range(4)]
    c.branch("==", 3, 0, end)
    c.mark(loop)
    c.load(2, 1, 0, 1)
    c.branch("!=", 2, 255, duplicate)
    advance(c)
    c.jump(step)
    c.mark(duplicate)
    c.alu("+", 1, 8)
    c.mark(step)
    if capacity > 1:
        c.alu("-", 3, 1)
        c.repeat_bounds[len(c.insns)] = capacity - 1
        c.branch("!=", 3, 0, loop)
    c.mark(end)
    c.sections.append(("lookup data", len(c.insns)))
    c.cached_key = None


def previous_binding(c, words, source):
    if (not c.record_bounds or not c.typed_ranges or not c.optimize or c.slot_reuse
            or words[4] != "field" or "mut" in source.flags or c.outlining):
        return None
    pos = c.body_index
    if not pos or c.p.body[pos-1][1] != ["__rbi_endlookup"]:
        return None
    for i in range(pos-2, -1, -1):
        row = c.p.body[i][1]
        if row[0] == "__rbi_lookup":
            if row[2:7] == words[2:7]:
                return c.lookup_accounts.get(row[1])
            return None
        if row[0] not in ("let", "var", "require") and "=" not in row:
            return None
    return None


def begin(c, words):
    _, name, tail, source, mode, operand, length, status, *layout = words
    check(c.typed_integers and not c.selection and c.p.remaining
          and c.p.remaining[2] == "lookup" and tail == c.p.remaining[0]
          and name not in c.lookup_accounts and source in c.p.accounts,
          "invalid lookup binding")
    size, error, cap = int(length), int(status), c.p.remaining[1]
    check(1 <= size <= 32767-88 and 16 <= error < 2**31, "invalid lookup size or error")
    declared, span = fields(layout, 88)
    check(not layout or span == size and not set(declared).intersection(META),
          "lookup layout size mismatch")
    check(not c.loops or cap * c.loops[-1][-1] < 2**31, "lookup loop budget exceeded")
    src = c.account(source)
    check("fresh" not in src.flags or source in c.created, "uninitialized lookup source")
    previous = previous_binding(c, words, src)
    if previous is not None:
        c.load(1, FP, previous.slot)
    elif c.body_index in c.record_accesses:
        from .record_bounds import emit
        check(mode == "offset" and operand in c.locals and not c.locals[operand][1],
              "expected immutable key snapshot")
        offset = emit(c, c.record_accesses[c.body_index], src)
    elif mode == "offset":
        check(operand in c.locals and not c.locals[operand][1], "expected key offset snapshot")
        c.load(2, FP, c.locals[operand][0])
        c.mov(4, c.base(src, 4))
        c.load(3, 4, 80)
        c.check("<", 3, 32, 13)
        c.alu("-", 3, 32)
        c.check(">", 2, 3, 13, reg=True)
        c.alu("+", 4, 2, reg=True)
        offset = 88
    else:
        offset, kind = src.lookup(operand)
        check(mode == "field" and kind == "pubkey", "expected fixed public key")
        c.mov(4, c.base(src, 4))

    account = Account(c.p.declare(name), fields=declared, size=size,
                      minimum=size, slot=c.reserve(8))
    c.lookup_accounts[name] = account
    c.selection = account, len(c.loops), len(c.blocks)
    c.tail_used = True
    if previous is not None:
        c.store(FP, account.slot, 1)
        return
    c.load(1, FP, c.start_extra)
    c.load(5, FP, c.extra)
    missing = c.error(c.abi_errors.get("custom." + str(error), error))
    loop, miss, found = c.label(), c.label(), c.label()
    c.branch("==", 5, 0, missing)
    c.mark(loop)
    c.load(2, 1, 0, 1)
    c.check("!=", 2, 255, c.abi_errors.get("duplicate." + tail, c.abi_errors.get("alias", 2)))
    c.compare_keys((4, offset), (1, 8), miss)
    c.jump(found)
    c.mark(miss)
    if cap > 1:
        advance(c)
        c.alu("-", 5, 1)
        c.repeat_bounds[len(c.insns)] = cap - 1
        c.branch("!=", 5, 0, loop)
    c.jump(missing)
    c.mark(found)
    c.load(4, FP, c.pid)
    c.compare_keys((1, 40), (4, 0), c.error(c.abi_errors.get("owner." + tail, 9)))
    c.load(2, 1, 80)
    c.check("!=", 2, size, c.abi_errors.get("size." + tail, 6))
    c.store(FP, account.slot, 1)


def check_scope(c, head):
    if not c.selection:
        return
    _, depth, branches = c.selection
    check(head not in ("invoke", "create_pda", "close_pda", "move_lamports", "close", "__rbi_close_owned"),
          "effect during account lookup")
    if head in ("end", "else"):
        check(len(c.blocks) > branches, "branch crosses lookup scope")
    if head == "done":
        check(len(c.loops) > depth, "loop crosses lookup scope")
    if head == "__rbi_endlookup":
        check((len(c.loops), len(c.blocks)) == (depth, branches), "unclosed lookup control")
