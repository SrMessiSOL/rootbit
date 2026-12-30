"""Independent declarative admission and post-state for a fixed scalar ABI."""
import ast
import re

import z3 as z

from rb.language import check
from rb.branches import compare, word


def widen(value, bits):
    check(z.is_bv(value) and value.size() <= bits <= 256, "expected unsigned expression up to 256 bits")
    return z.ZeroExt(bits - value.size(), value) if bits != value.size() else value


def align(left, right):
    check(z.is_bv(left) and z.is_bv(right), "expected unsigned operands")
    bits = max(left.size(), right.size())
    return widen(left, bits), widen(right, bits)


def truth(value):
    check(z.is_bool(value), "expected a predicate")
    return value


def expression(text, env):
    """A value and the exact condition under which the chosen expression is defined."""
    tree = ast.parse(text, mode="eval")
    check(sum(1 for _ in ast.walk(tree)) <= 192, "promise expression too large")

    def visit(n):
        if isinstance(n, ast.Constant):
            check(type(n.value) is int and 0 <= n.value < 2**64, "expected unsigned word literal")
            return z.BitVecVal(n.value, max(1, n.value.bit_length())), z.BoolVal(True)
        if isinstance(n, (ast.Name, ast.Attribute)):
            key = ast.unparse(n)
            check(key in env, f"unknown initial field {key}")
            return env[key], z.BoolVal(True)
        if isinstance(n, ast.IfExp):
            c, test = visit(n.test)
            a, left = visit(n.body)
            b, right = visit(n.orelse)
            return z.If(truth(c), *align(a, b)), z.And(test, z.If(c, left, right))
        if isinstance(n, ast.BoolOp):
            both = isinstance(n.op, ast.And)
            value, valid = z.BoolVal(both), z.BoolVal(True)
            for sub in n.values:
                term, defined = visit(sub)
                valid = z.And(valid, z.Implies(value if both else z.Not(value), defined))
                value = (z.And if both else z.Or)(value, truth(term))
            return value, valid
        if isinstance(n, ast.Compare):
            check(len(n.ops) == 1, "use one comparison at a time")
            a, left = visit(n.left)
            b, right = visit(n.comparators[0])
            name = {ast.Eq: "==", ast.NotEq: "!=", ast.Gt: ">", ast.GtE: ">=",
                    ast.Lt: "<", ast.LtE: "<="}.get(type(n.ops[0]))
            check(name, "unsupported comparison")
            return compare[name](*align(a, b)), z.And(left, right)
        check(isinstance(n, ast.BinOp), "unsupported promise expression")
        a, left = visit(n.left)
        b, right = visit(n.right)
        valid = z.And(left, right)
        if isinstance(n.op, (ast.Add, ast.Mult)):
            mul = isinstance(n.op, ast.Mult)
            bits = a.size()+b.size() if mul else max(a.size(), b.size())+1
            a, b = widen(a, bits), widen(b, bits)
            return (a*b if mul else a+b), valid
        left_bits = a.size()
        a, b = align(a, b)
        if isinstance(n.op, ast.Sub):
            # On the defined domain, 0 <= a-b <= a. Keep the complete
            # comparison even when a wider sum appears on the right.
            return z.Extract(left_bits-1, 0, a-b), z.And(valid, z.UGE(a, b))
        check(isinstance(n.op, (ast.FloorDiv, ast.Mod)), "use // or % for unsigned division")
        op = z.UDiv if isinstance(n.op, ast.FloorDiv) else z.URem
        return op(a, b), z.And(valid, b != 0)

    return visit(tree.body)


def schema(items, start):
    account = start == 88
    layout = {}
    for item in items:
        m = re.fullmatch(r"([A-Za-z][A-Za-z0-9_]*):(u8|u16|u32|u64|pubkey|opaque[1-9][0-9]{0,6}|words[1-9][0-9]{0,3})", item)
        check(m and m[1] not in layout, "invalid or repeated ABI field")
        layout[m[1]] = start, m[2]
        if m[2].startswith("words"):
            extent = int(m[2][5:])
            check(account and start % 8 == 0 and 8 <= extent <= 4096 and extent % 8 == 0,
                  "word views require aligned account regions of 8 to 4096 bytes")
            start += extent
        elif m[2].startswith("opaque"):
            check(account, "opaque regions are account-only")
            start += int(m[2][6:])
        elif m[2] == "pubkey":
            start += 32
        else:
            start += int(m[2][1:]) // 8
    return layout, start


def parse(raw):
    lines = [s.partition("#")[0].strip() for s in raw.decode("utf8").splitlines()]
    lines = [s for s in lines if s]
    check(len(lines) >= 5 and lines[0].startswith("source "), "expected source path and contract")
    path = lines[0].split(maxsplit=1)[1]
    inputs = lines[1].split()
    check(inputs[0] == "input", "expected input layout")
    roles = []
    pos = 2
    while pos < len(lines) and lines[pos].startswith("account "):
        role = lines[pos].split()
        check(len(role) >= 3 and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", role[1]), "invalid account")
        name = role[1]
        items = role[2:]
        fixed_metadata_size = None
        tail_bytes = None
        if items[-1].startswith("tail="):
            value=items.pop()[5:]
            check(re.fullmatch(r"[0-9]{1,4}",value) and 8<=int(value)<=4096 and int(value)%8==0,
                  "expected explicit aligned tail extent of 8 to 4096 bytes")
            tail_bytes=int(value)
        if items[-1].startswith("size="):
            value = items.pop()[5:]
            check(re.fullmatch(r"[0-9]{1,8}",value) and int(value) <= 10*1024*1024,
                  "invalid metadata-only loader length")
            fixed_metadata_size = int(value)
        first = next((i for i,x in enumerate(items) if ":" in x),len(items))
        flags = items[:first]
        check(len(flags) == len(set(flags)) and set(flags) <= {"signer","mut","owned","prefix"}, "invalid account flags")
        check("mut" not in flags or "owned" in flags, "fixed mutable record must be owned")
        fields,end = schema(items[first:],88)
        check((bool(fields) != (fixed_metadata_size is not None)) and
              name not in [x[0] for x in roles], "expected fixed fields or metadata-only size")
        check(fixed_metadata_size is None or "mut" not in flags, "metadata-only account must be read-only")
        check(("prefix" in flags)==(tail_bytes is not None) and (tail_bytes is None or
              fields and fixed_metadata_size is None and {"mut","owned"}<=set(flags)),
              "prefix proof requires explicit owned writable tail extent")
        roles.append((name,set(flags),fields,end,fixed_metadata_size,tail_bytes))
        pos += 1
    check(1 <= len(roles) <= 4 and any("mut" in x[1] for x in roles), "expected one to four fixed accounts")
    return path, (schema(inputs[1:],0), roles), lines[pos:]


def match_layout(program, declared):
    (inputs, size), roles = declared
    check(list(program.accounts) == [x[0] for x in roles] and not program.pdas
          and not program.remaining and not program.group
          and size == program.input_size and inputs == program.inputs,
          "expected exact fixed account ABI")
    lengths, views, tails, word_views = {}, set(), {}, {}
    for name,flags,fields,end,metadata_size,tail_bytes in roles:
        a = program.accounts[name]
        check(a.flags == flags and not a.alias and not a.target and not a.pinned
              and not a.interface and fields.keys() == a.fields.keys(),
              "ABI differs from promise")
        for field,(offset,kind) in fields.items():
            actual_offset,actual_kind=a.fields[field]
            check(offset==actual_offset,"ABI field offset differs")
            if kind!=actual_kind:
                if kind.startswith("words"):
                    extent = int(kind[5:])
                    check(actual_kind == "opaque"+str(extent) and offset % 8 == 0,
                          "word view must match exact aligned opaque region")
                    word_views[name+"."+field] = extent
                else:
                    check(kind=="pubkey" and actual_kind=="opaque32",
                          "only read-only 32-byte key view supported")
                    views.add(name+"."+field)
        if tail_bytes is not None:
            check(a.size is None and a.minimum==end-88 and a.minimum%8==0,
                  "prefix header differs from promise")
            tails[name]=tail_bytes
        elif metadata_size is None:
            check(a.size == end-88,"ABI differs from promise")
        else:
            check(a.size is None and not a.fields and "mut" not in a.flags,"expected metadata-only source account")
            lengths[name]=metadata_size
    return lengths, views, tails, word_views


def example(line, env):
    op, *items = line.split()
    check(op == "example", "conditional property requires an example")
    values = {}
    for item in items:
        name, eq, raw = item.partition("=")
        check(eq and name in env and name not in values and re.fullmatch("[0-9]+", raw),
              "invalid example field")
        values[name] = int(raw)
        check(values[name] < 2**64, "example outside u64")
    check(values.keys() == env.keys(), "supply every example value")
    return z.And(*(env[key] == value for key, value in values.items()))


def policy(lines, env, fields, partial=False, tails=None, word_views=None):
    allow, defined, updates = [], [], {}
    for line in lines:
        op, _, tail = line.partition(" ")
        if op == ("when" if partial else "allow"):
            check(not updates, "declare predicates before effects")
            value, valid = expression(tail.strip(), env)
            allow.append(truth(value))
            defined.append(valid)
        elif op == "set":
            target, eq, expr = tail.partition("=")
            target = target.strip()
            check(eq and target in fields and target not in updates, "invalid or duplicate assignment")
            value, valid = expression(expr.strip(), env)
            check(z.is_bv(value), "expected an unsigned post-state")
            updates[target] = value, valid
        elif op in ("clear_words","keep_words"):
            region = tail.strip()
            check(not partial and region in (word_views or {}), "expected explicit word view")
            for i in range(word_views[region]//8):
                name=region+".__word"+str(i)
                check(name in fields and name not in updates,"missing or repeated region word")
                updates[name]=(word(0) if op=="clear_words" else env[name]),z.BoolVal(True)
        elif op in ("clear_tail","keep_tail"):
            role=tail.strip()
            check(not partial and role in (tails or {}),"expected explicit prefix extent")
            for i in range(tails[role]//8):
                name=role+".__tail"+str(i)
                check(name in fields and name not in updates,"missing or repeated tail cell")
                updates[name]=(word(0) if op=="clear_tail" else env[name]),z.BoolVal(True)
        else:
            check(op == "keep" and tail.split(), "unknown or empty promise instruction")
            for target in tail.split():
                check(target in fields and target not in updates, "invalid or duplicate keep")
                updates[target] = env[target], z.BoolVal(True)
    check(allow and updates and (partial or set(updates) == fields),
          "declare admission and every field exactly once")
    return z.And(*allow), z.And(*defined), updates
