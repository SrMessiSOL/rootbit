"""Checked statement calls and scoped borrows. Expansion precedes scalar typing."""

import ast, re
from .language import check, ident
from .numeric import TYPES
from .codec import MAX_SOURCE

PREFIX = "rbblock_"


def expand(source):
    check(PREFIX not in source, "reserved block name")
    lines = [s.strip() for s in source.splitlines() if s.strip()]
    structs, methods, arrays, objects, leaves = {}, {}, {}, {}, {}
    indexed = {}
    strided = set()
    body = []
    fn_names = set()
    serial = 0

    def fresh():
        nonlocal serial
        serial += 1
        check(serial <= 2048, "block expansion limit")
        return PREFIX + str(serial)

    def parameters(text):
        return [s.strip() for s in text.split(",")] if text.strip() else []

    while lines:
        line = lines.pop(0)
        header = re.match(r"(?:native )?fn ((?:\w+\.)?\w+)\(", line)
        if header:
            check(header[1] not in fn_names, "duplicate function")
            fn_names.add(header[1])
        if line.startswith("struct "):
            check(
                len(line.split()) >= 3 and all(p.count(":") == 1 for p in line.split()[2:]),
                "malformed struct",
            )
            _, name, *parts = line.split()
            structs[name] = [tuple(p.split(":", 1)) for p in parts]
        if line.startswith("native fn "):
            m = re.fullmatch(r"native fn (\w+)\(([^()]*)\)\s*->\s*u64\s*=\s*(.+)", line)
            check(m, "expected native u64 expression")
            name = ident(m[1])
            args = parameters(m[2])
            check(
                name not in leaves
                and name not in TYPES | {"len"}
                and 1 <= len(args) <= 4
                and all(re.fullmatch(r"\w+:\s*u64", a) for a in args),
                "native parameters must be one to four u64s",
            )
            keys = [ident(a.split(":")[0]) for a in args]
            tree = ast.parse(m[3], mode="eval").body
            calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
            check(
                all(
                    isinstance(n.func, ast.Name)
                    and n.func.id in leaves
                    and not n.keywords
                    and len(n.args) == len(leaves[n.func.id][0])
                    for n in calls
                ),
                "expected earlier native function",
            )
            targets = {id(n.func) for n in calls}
            check(
                len(set(keys)) == len(keys)
                and all(
                    (
                        isinstance(
                            n,
                            (
                                ast.Name,
                                ast.Load,
                                ast.Call,
                                ast.BinOp,
                                ast.Add,
                                ast.Sub,
                                ast.Mult,
                                ast.Div,
                                ast.Mod,
                            ),
                        )
                        or isinstance(n, ast.Constant)
                        and type(n.value) == int
                        and 0 <= n.value < 2**64
                    )
                    and (not isinstance(n, ast.Name) or n.id in keys or id(n) in targets)
                    for n in ast.walk(tree)
                ),
                "unsupported native expression",
            )
            for n in calls:
                n.func.id = "__rbi_leaf_" + n.func.id
            leaves[name] = keys, ast.unparse(tree)
            continue
        if line.startswith("fn ") and "=" not in line:
            m = re.fullmatch(r"fn (?:(\w+)\.)?(\w+)\(([^()]*)\)(?:\s*->\s*(\w+))?", line)
            check(m, "invalid block header")
            owner, name, args, out = m.groups()
            pars = parameters(args)
            if owner:
                check(
                    owner in structs and pars and pars.pop(0) == "mut self" and not out,
                    "expected mutable method",
                )
            else:
                check(out in structs or out in TYPES, "invalid result type")
            sig = {}
            for param in pars:
                key, _, kind = param.partition(":")
                check(
                    ident(key) not in sig and key != "self" and kind.strip() in TYPES,
                    "expected unique scalar argument",
                )
                sig[key] = kind.strip()
            check(
                "endfn" in lines and (owner, ident(name)) not in methods,
                "missing endfn or duplicate function",
            )
            pos = lines.index("endfn")
            methods[owner, name] = (sig, out, lines[:pos])
            del lines[: pos + 1]
            continue
        if line.startswith(("account ", "input ")):
            prefix = line.split()[1] + "." if line.startswith("account ") else ""

            def field(m):
                key, kind, count = m.groups()
                if kind not in structs:
                    return m[0]
                if not count:
                    objects[prefix + key] = kind
                    return m[0]
                n = int(count)
                check(
                    1 <= n <= 64 and prefix + key not in arrays,
                    "fixed record array requires 1..64 elements",
                )
                fields = structs[kind]
                check(
                    len(set(k for k, _ in fields)) == len(fields), "duplicate array record member"
                )
                if (
                    fields
                    and all(t == "u64" for _, t in fields)
                    and n * len(fields) <= 1024
                    and prefix
                ):
                    backing = fresh()
                    indexed[prefix + key] = (prefix + backing, fields)
                    arrays[prefix + key] = range(n), kind
                    return f"{backing}:u64[{n * len(fields)}]"
                if (
                    n >= 4
                    and prefix
                    and fields
                    and all(t in TYPES and int(t[1:]) <= 64 for _, t in fields)
                    and n * sum(int(t[1:]) // 8 for _, t in fields) <= 1024
                ):
                    backing = fresh()
                    indexed[prefix + key] = (prefix + backing, fields)
                    strided.add(base_name := prefix + key)
                    arrays[base_name] = range(n), kind
                    return f"{backing}:{kind}[{n}]"
                slots = [fresh() for _ in range(n)]
                arrays[prefix + key] = slots, kind
                for k in slots:
                    objects[prefix + k] = kind
                return " ".join(k + ":" + kind for k in slots)

            line = re.sub(r"\b(\w+):(\w+)(?:\[(\d+)\])?", field, line)
        body.append(line)
    output = []

    def emit(s):
        check(len(output) < 8192, "expanded statement limit")
        output.append(s)

    def splitcall(text):
        n = ast.parse(text, mode="eval").body
        check(isinstance(n, ast.Call) and not n.keywords, "expected positional call")
        return ast.unparse(n.func), [ast.unparse(a) for a in n.args]

    def replace(s, names):
        return re.sub(
            r"\b[A-Za-z_]\w*(?:\.\w+)*",
            lambda m: names.get(
                m[0],
                names.get(m[0].split(".")[0], m[0].split(".")[0]) + m[0][len(m[0].split(".")[0]) :],
            ),
            s,
        )

    def closed(expr, names):
        try:
            tree = ast.parse(expr, mode="eval")
        except SyntaxError:
            raise ValueError("invalid block expression")
        calls = {
            n.func.id
            for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        for n in ast.walk(tree):
            if isinstance(n, ast.Name):
                check(
                    n.id in names or n.id in calls and n.id in fn_names | TYPES,
                    "block cannot capture " + n.id,
                )

    def block(rows, depth=0, results=None):
        check(depth <= 12, "recursive block expansion")
        results = {} if results is None else results.copy()
        rows = list(rows)
        scopes = []
        while rows:
            line = replace(rows.pop(0), results)
            if line.startswith(("if ", "for ")):
                scopes.append(results.copy())
            if line in ("end", "done", "else") and scopes:
                results = scopes[-1].copy()
                if line != "else":
                    scopes.pop()
            m = re.fullmatch(r"with mut ([\w.]+)\[(.+)\] as (\w+)", line)
            if m:
                base, index, alias = m.groups()
                check(
                    base in arrays and "." in base and "endwith" in rows,
                    "expected mutable account record array",
                )
                ident(alias)
                end = rows.index("endwith")
                inner = rows[:end]
                del rows[: end + 1]
                check(
                    not any("with mut " in s or re.search(r"(?<![\w.])"+re.escape(base)+r"\b", s) for s in inner),
                    "overlapping record borrow",
                )
                slots, _ = arrays[base]
                pos = fresh()
                emit(f"let {pos}:u64 = {index}")
                emit(f"require {pos} < {len(slots)}")
                if base in indexed:
                    backing, fields = indexed[base]
                    receiver = fresh()
                    objects[receiver] = arrays[base][1]
                    start = len(output)
                    block([replace(s, {alias: receiver}) for s in inner], depth + 1, results)
                    mapping = {
                        receiver + "." + field: f"{backing}[{pos} * {len(fields)} + {j}]"
                        for j, (field, _) in enumerate(fields)
                    }
                    if base in strided:
                        mapping = {
                            receiver + "." + field: f"{backing}.{field}[{pos}]"
                            for field, _ in fields
                        }
                    for j in range(start, len(output)):
                        output[j] = replace(output[j], mapping)
                    continue
                for i, k in enumerate(slots):
                    emit(f"if {pos} == {i}")
                    block(
                        [replace(s, {alias: base.split(".")[0] + "." + k}) for s in inner],
                        depth + 1,
                        results,
                    )
                    emit("end")
                continue
            call = re.fullmatch(r"(?:(?:let) (\w+):(\w+) = )?((?:\w+\.)*\w+)\((.*)\)", line)
            if not call:
                emit(line)
                continue
            dst, t, fn, _ = call.groups()
            recv, _, name = fn.rpartition(".")
            key = (objects.get(recv, "?") if recv else None, name)
            if key not in methods:
                emit(line)
                continue
            sig, out, stmts = methods[key]
            args = splitcall(line.partition(" = ")[2] if dst else line)[1]
            check(
                len(sig) == len(args) and out == t and bool(dst) == bool(out),
                "block signature mismatch",
            )
            names = {"self": recv} if recv else {}
            for (param, kind), arg in zip(sig.items(), args):
                names[param] = fresh()
                emit(f"let {names[param]}:{kind} = {arg}")
            translated = []
            level = 0
            counters = []
            for s in stmts[:-1] if out else stmts:
                decl = re.fullmatch(r"(let|var) (\w+):(\w+) = (.+)", s)
                if decl:
                    mode, k, kind, rhs = decl.groups()
                    check(ident(k) not in names, "duplicate block local")
                    closed(rhs, names)
                    rhs = replace(rhs, names)
                    names[k] = fresh()
                    translated.append(f"{mode} {names[k]}:{kind} = {rhs}")
                else:
                    loop = re.fullmatch(r"for (\w+) in 0\.\.(\d+)", s)
                    if loop:
                        k = ident(loop[1])
                        check(k not in names, "duplicate loop counter")
                        names[k] = fresh()
                        counters.append((k, level))
                        translated.append(f"for {names[k]} in 0..{loop[2]}")
                        continue
                    if s == "done":
                        check(counters and counters[-1][1] == level, "unbalanced function loop")
                        del names[counters.pop()[0]]
                        translated.append(s)
                        continue
                    if s.startswith("if "):
                        closed(s[3:], names)
                        level += 1
                    if s.startswith("require "):
                        closed(s[8:].partition(" else ")[0], names)
                    elif s == "end":
                        level -= 1
                    elif s != "else" and not s.startswith("if "):
                        target, eq, _ = s.partition(" = ")
                        closed(s.partition(" = ")[2], names)
                        check(
                            eq and (target in names or recv and target.startswith("self.")),
                            "unexpected block statement",
                        )
                    check(level >= 0, "unbalanced block")
                    translated.append(replace(s, names))
            check(level == 0 and not counters, "unbalanced function")
            local = block(translated, depth + 1)
            if out:
                check(stmts and stmts[-1].startswith("return "), "expected terminal return")
                closed(stmts[-1][7:], dict(names, **{out: out}))
                value = replace(replace(stmts[-1][7:], names), local)
                if out in TYPES:
                    emit(f"let {dst}:{out} = {value}")
                else:
                    ctor, fields = splitcall(value)
                    check(
                        ctor == out
                        and len(fields) == len(structs[out])
                        and not any(k.startswith(dst + ".") for k in results),
                        "record constructor mismatch",
                    )
                    for (k, kind), arg in zip(structs[out], fields):
                        check(kind in TYPES, "expected scalar result field")
                        dest = fresh()
                        results[dst + "." + k] = dest
                        emit(f"let {dest}:{kind} = {arg}")
        return results

    block(body)
    result = "\n".join(output)
    check(len(result) <= MAX_SOURCE, "block source expansion too large")
    return result, leaves
