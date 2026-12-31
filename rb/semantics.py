"""Layout-free checked scalar bodies and scoped source access rules."""

import ast
import re
from dataclasses import dataclass
from .language import (
    ACCOUNT_FLAGS, MAX_ACCOUNT_DATA, PLAIN_DATA_FLAGS, address, check, check_runtime_data, ident,
    runtime_data_modifier,
)
from .typed_calls import Signature
from .effects import AccountRole, derive, invocation
from .record_views import READ_I128, WRITE_I128, STORE_U8

INTS = {s + str(w) for s in "iu" for w in (8, 16, 32, 64, 128, 256)}
OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod)


@dataclass(frozen=True)
class Expr:
    kind: str
    node: ast.expr
    children: tuple = ()


@dataclass(frozen=True)
class Statement:
    line: int
    op: str
    target: str = ""
    value: Expr | None = None
    error: str = ""
    limit: int | None = None
    index: Expr | None = None


@dataclass(frozen=True)
class Body:
    signature: Signature | None
    statements: tuple
    writes: tuple


def zero_key_literal(node):
    """Recognize the checked literal only in a fixed public key assignment."""
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "zero_key" and not node.args and not node.keywords)


def entry_query(name, records, functions):
    """Resolve an entry read only in the absence of a source declaration."""
    if (name in ("rent_minimum", "wire8", "wire64", "wire_len", "key_word")
            and name not in records and (None, name) not in functions):
        return name
    return None


class Analyzer:
    def __init__(self, records, signatures):
        self.records = records
        self.signatures = signatures
        self.edges = {k: set() for k in signatures}

    def lookup(self, path):
        root, *fields = path.split(".")
        kind = self.env.get(root)
        check(root not in self.uncreated or fields == ["key"], "create PDA before accessing its data")
        for field in fields:
            kind = self.records.get(kind, {}).get(field)
        check(kind is not None, "unknown value " + path)
        return kind

    def copyable_record(self, kind):
        return (kind in self.records and not kind.startswith("@")
                and all(k in INTS and not k.endswith("256") for k in self.records[kind].values()))

    def check_data_read(self, name):
        # Raw reads have no field path for lookup() to check. The byte interval
        # can overlap an active record even if the offset is a runtime input.
        role = self.context[0][name]
        check(role.layout != "alias" and not role.remaining, "expected canonical single account")
        check(name not in self.uncreated, "create PDA before accessing its data")
        check(name != self.loan_account, "raw data read during exclusive record borrow")

    def array(self, path):
        spec = self.lookup(path)
        m = re.fullmatch(r"(\w+)\[(?:(\w+)<=)?(\d+)\]", spec)
        check(m and m[1] in INTS and 0 < int(m[3]) <= 1024, "expected scalar array or slice")
        return m[1], int(m[3])

    def key_span(self, path):
        m = re.fullmatch(r"pubkey\[(\d+)\]", self.lookup(path))
        if m:
            check(1 <= int(m[1]) <= 1024, "invalid key array capacity")
            return int(m[1])
        return None

    def key_operand(self, node):
        if isinstance(node, ast.Subscript):
            cap = self.key_span(ast.unparse(node.value))
            check(cap, "expected a fixed pubkey array")
            return Expr("pubkey", node, (self.key_index(node.slice, cap),))
        check(isinstance(node, (ast.Name, ast.Attribute))
              and self.lookup(ast.unparse(node)) == "pubkey", "expected key equality or copy")
        return Expr("pubkey", node)

    def key_index(self, node, cap):
        check(isinstance(node, (ast.Name, ast.Constant, ast.Attribute)),
              "use a scalar for a pubkey index")
        idx = self.index(node)
        check(idx.kind in ("u8", "u64"), "expected u8 or u64 key index")
        if isinstance(node, ast.Constant):
            check(node.value < cap, "array index out of bounds")
        return idx

    def index(self, n):
        v = self.expr(n)
        check(
            v.kind in INTS and v.kind.startswith("u") and v.kind != "u256",
            "unsigned index required",
        )
        return v

    def callee(self, node):
        path = ast.unparse(node.func)
        receiver, _, name = path.rpartition(".")
        key = (self.lookup(receiver) if receiver else None, name)
        check(key in self.signatures, "unknown function " + path)
        if self.key is not None:
            self.edges[self.key].add(key)
        return self.signatures[key]

    def infer(self, n):
        if isinstance(n, ast.Subscript):
            if self.key_span(ast.unparse(n.value)):
                return "pubkey"
            return self.array(ast.unparse(n.value))[0]
        if isinstance(n, ast.Call) and ast.unparse(n.func) == "len":
            return "u64"
        if isinstance(n, (ast.Name, ast.Attribute)):
            return self.lookup(ast.unparse(n))
        if isinstance(n, ast.BinOp):
            return self.infer(n.left) or self.infer(n.right)
        if isinstance(n, ast.UnaryOp):
            return self.infer(n.operand)
        if isinstance(n, ast.Call):
            name = ast.unparse(n.func)
            if name in ("key_at", "key_matches", "owned_by_key"):
                return "u64"
            if name == "bump_of":
                return "u8"
            if name == "clock_unix_timestamp":
                return "i64"
            if name in INTS or name in self.records:
                return name
            if entry_query(name, self.records, self.signatures):
                return "u64"
            if name in ("load8", "load16", "load32", "load64", "is_zero", "clock_slot", "data_len"):
                return "u64"
            if name in ("load128", "mul_div_floor"):
                return "u128"
            if name in (READ_I128, WRITE_I128):
                return "i128" if name == READ_I128 else "u128"
            return self.callee(n).result
        return None

    def expr(self, n, t=None):
        t = t or self.infer(n) or "u64"
        check(t in INTS or t in self.records, "unknown result type")
        children = ()
        negative = isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub)
        literal = n.operand if negative else n
        if isinstance(literal, ast.Constant):
            check(type(literal.value) is int and t in INTS, "expected integer literal")
            limit = 1 << (int(t[1:]) - int(t.startswith("i")))
            check(
                (t.startswith("i") and literal.value <= limit)
                if negative
                else literal.value < limit,
                "integer literal out of range",
            )
        elif isinstance(n, ast.Subscript):
            check(self.array(ast.unparse(n.value))[0] == t, "wrong element type")
            children = (self.index(n.slice),)
        elif isinstance(n, (ast.Name, ast.Attribute)):
            check(self.lookup(ast.unparse(n)) == t, "use an explicit integer conversion")
        elif negative:
            check(t in INTS, "integer negation required")
            children = (self.expr(n.operand, t),)
        elif isinstance(n, ast.BinOp):
            check(t in INTS and isinstance(n.op, OPS), "invalid arithmetic")
            children = (self.expr(n.left, t), self.expr(n.right, t))
        elif isinstance(n, ast.Call):
            name = ast.unparse(n.func)
            check(not n.keywords, "expected positional arguments")
            query = entry_query(name, self.records, self.signatures)
            if query in ("wire_len", "wire8", "wire64"):
                check(self.key is None and t == "u64" and len(n.args) == int(name != "wire_len"),
                      "invalid instruction read")
                children = tuple(self.expr(arg, "u64") for arg in n.args)
            elif query == "key_word":
                check(self.key is None and t == "u64" and len(n.args) == 2
                      and isinstance(n.args[0], ast.Name) and n.args[0].id in self.context[0]
                      and self.env.get(n.args[0].id) == "@" + n.args[0].id
                      and self.lookup(n.args[0].id + ".key") == "pubkey"
                      and isinstance(n.args[1], ast.Constant) and type(n.args[1].value) is int
                      and 0 <= n.args[1].value < 4, "expected account and literal key word 0..3")
            elif name in ("key_at", "key_matches", "owned_by_key"):
                check(self.key is None and t == "u64" and len(n.args) == (2 if name == "owned_by_key" else 3)
                      and isinstance(n.args[0], ast.Name) and n.args[0].id in self.context[0]
                      and self.env.get(n.args[0].id) == "@" + n.args[0].id, "invalid account read")
                self.check_data_read(n.args[0].id)
                if name == "owned_by_key":
                    check(isinstance(n.args[1], ast.Constant), "expected literal owner")
                    address(n.args[1].value)
                else:
                    check(isinstance(n.args[2], ast.Name) and n.args[2].id in self.context[0]
                          and self.lookup(n.args[2].id+".key") == "pubkey", "invalid account key")
                    children = (self.expr(n.args[1], "u64"),)
            elif name == "bump_of":
                check(self.key is None and t == "u8" and len(n.args) == 1
                      and isinstance(n.args[0], ast.Name) and n.args[0].id in self.context[2]
                      and not self.context[2][n.args[0].id].external, "expected local PDA")
            elif query == "rent_minimum":
                check(self.key is None and t == "u64" and len(n.args) == 1,
                      "expected entry rent_minimum(space:u64)")
                children = (self.expr(n.args[0], "u64"),)
            elif name == "clock_slot":
                check(t == "u64" and not n.args and self.key is None, "expected entry clock_slot()")
            elif name == "clock_unix_timestamp":
                check(t == "i64" and not n.args and self.key is None,
                      "expected entry clock_unix_timestamp()")
            elif name in ("load8", "load16", "load32", "load64", "load128", "is_zero", "data_len"):
                check(
                    t == ("u128" if name == "load128" else "u64")
                    and len(n.args) == (1 if name == "data_len" else 3 if name == "is_zero" else 2)
                    and isinstance(n.args[0], ast.Name)
                    and n.args[0].id in self.context[0]
                    and self.env.get(n.args[0].id) == "@" + n.args[0].id,
                    "expected account memory read",
                )
                self.check_data_read(n.args[0].id)
                if name == "is_zero":
                    check(
                        isinstance(n.args[2], ast.Constant)
                        and type(n.args[2].value) is int
                        and 1 <= n.args[2].value <= 256,
                        "expected byte length 1..256",
                    )
                if name in ("load8", "load16", "load32", "load64", "load128", "is_zero"):
                    children = (self.expr(n.args[1], "u64"),)
            elif name in (READ_I128, WRITE_I128):
                source, result = ("u128", "i128") if name == READ_I128 else ("i128", "u128")
                check(self.key is None and len(n.args) == 1 and t == result,
                      "invalid signed record access")
                children = (self.expr(n.args[0], source),)
            elif name == "len":
                check(t == "u64" and len(n.args) == 1, "expected len(view)")
                path = ast.unparse(n.args[0])
                if self.key is not None or path not in self.context[0] or self.context[0][path].remaining != "group":
                    self.array(path)
            elif name in INTS:
                check(t == name and len(n.args) == 1, "expected checked conversion")
                src = self.infer(n.args[0]) or t
                check(src in INTS, "integer cast required")
                children = (self.expr(n.args[0], src),)
            elif name == "mul_div_floor":
                check(t == "u128" and len(n.args) in (3, 4), "invalid ratio")
                children = tuple(self.expr(a, t) for a in n.args)
            else:
                if name in self.records:
                    check(t == name, "wrong constructor")
                    kinds = tuple(self.records[name].values())
                    check(self.copyable_record(name), "expected flat scalar record constructor")
                else:
                    sig = self.callee(n)
                    check(t == sig.result, "function result type mismatch")
                    kinds = tuple(k for _, k in sig.parameters)
                check(len(kinds) == len(n.args), "function signature mismatch")
                children = tuple(self.expr(a, k) for a, k in zip(n.args, kinds))
        else:
            raise ValueError("unsupported checked expression")
        return Expr(t, n, children)

    def body(self, rows, signature=None, inputs=None, writable=(), method=False):
        self.key = (signature.owner, signature.name) if signature else None
        self.env = dict(signature.parameters if signature else inputs or {})
        if signature and signature.owner:
            self.env["self"] = signature.owner
        mutable = set(writable)
        roles, targets, pdas = self.context
        self.uncreated = set() if signature else {k for k, role in roles.items() if role.layout == "fresh"}
        if method:
            mutable.add("self")
        scopes = []
        group_used = False
        selected = None
        lookup_names = set()
        loan_target = {}
        self.loan_account = None
        bounds = []
        protected = set()

        budget = 4096

        def lengths(prefix, fields, depth=0):
            nonlocal budget
            budget -= len(fields)
            check(budget >= 0, "aggregate expansion limit")
            check(depth < 14, "record nesting too deep")
            for name, kind in fields.items():
                m = re.fullmatch(r"\w+\[(\w+)<=\d+\]", kind)
                if m:
                    protected.add(prefix + m[1])
                if kind in self.records:
                    lengths(prefix + name + ".", self.records[kind], depth + 1)

        if not signature or signature.owner:
            lengths("", self.env)
        statements = []
        writes = []
        line = signature.line if signature else 0

        def parse(expr):
            n = ast.parse(expr, mode="eval").body
            check(sum(1 for _ in ast.walk(n)) <= 256, "integer expression too large")
            return n

        try:
            for line, s in rows:
                op = s.split()[0]
                view = re.fullmatch(r"slice (\w+) = ([\w.]+)\[(.+?)\.\.(.+)\]", s)
                store = re.fullmatch(r"([\w.]+)\[(.+?)\]\s*=\s*(.+)", s)
                change = re.fullmatch(r"(push|truncate)\(([\w.]+),\s*(.+)\)", s)
                if selected:
                    check(not re.search(r"\b(?:invoke|create_pda|move_lamports|close|close_pda|close_owned)\s*\(", s),
                          "effect during account lookup")
                if op == "lookup":
                    from .lookup import analyze_lookup
                    check(not signature and not selected and not self.loan_account,
                          "lookup requires an independent entry scope")
                    stmt, schema = analyze_lookup(self, line, s, parse)
                    selected = stmt.target
                    check(selected not in lookup_names, "use a fresh lookup name")
                    lookup_names.add(selected)
                    scopes.append((op, self.env.copy(), mutable.copy()))
                    roles[selected] = AccountRole(selected, False, False, True, False, layout="lookup")
                    self.records["@" + selected] = schema
                    self.env[selected] = "@" + selected
                    statements.append(stmt)
                elif op == "endlookup":
                    check(s == op and selected and scopes and scopes[-1][0] == "lookup",
                          "unexpected endlookup")
                    _, self.env, mutable = scopes.pop()
                    del roles[selected], self.records["@" + selected]
                    selected = None
                    statements.append(Statement(line, op))
                elif op == "with":
                    loan = re.fullmatch(r"with mut (\w+\.\w+)\[(.+)\] as (\w+)", s)
                    check(not signature and loan and ident(loan[3]) not in self.env and loan[3] not in self.group,
                          "expected fresh borrow alias")
                    base, index, alias = loan.groups()
                    role = roles.get(base.partition(".")[0])
                    spec = re.fullmatch(r"(\w+)\[(\d+)\]", self.lookup(base))
                    check(role and role.writable and (role.owned or role.layout == "fresh")
                          and spec and spec[1] in self.records and 1 <= int(spec[2]) <= 64,
                          "expected mutable fixed record array")
                    pos = self.expr(parse(index), "u64")
                    scopes.append(("with", self.env.copy(), mutable.copy()))
                    self.env[alias] = spec[1]
                    loan_target[alias] = base
                    self.loan_account = base.partition('.')[0]
                    mutable.add(alias)
                    statements.append(Statement(line, "with", alias, Expr(spec[1], parse(base)), limit=int(spec[2]), index=pos))
                elif op == "endwith":
                    check(s == op and scopes and scopes[-1][0] == "with", "unexpected endwith")
                    _, self.env, mutable = scopes.pop()
                    loan_target.clear()
                    self.loan_account = None
                    statements.append(Statement(line, "endwith"))
                elif re.fullmatch(r"[\w.]+\.\w+\(.*\)", s):
                    call = parse(s)
                    check(not signature and isinstance(call, ast.Call) and not call.keywords
                          and isinstance(call.func, ast.Attribute), "expected method call")
                    receiver = ast.unparse(call.func.value)
                    sig = self.callee(call)
                    check(sig.result is None and receiver.split(".")[0] in mutable
                          and len(call.args) == len(sig.parameters), "expected mutable receiver and matching arguments")
                    args = tuple(self.expr(arg, t) for arg, (_, t) in zip(call.args, sig.parameters))
                    root = receiver.split(".")[0]
                    check(root not in roles or roles[root].owned or roles[root].layout == "fresh",
                          "mutable method needs program ownership")
                    writes.append(loan_target.get(root, root) + receiver[len(root):])
                    statements.append(Statement(line, "method", receiver, Expr(sig.owner, call, args)))
                elif change:
                    action, base, rhs = change.groups()
                    check(
                        "." in base and base.split(".")[0] in mutable and "<=" in self.lookup(base),
                        "resize needs writable bounded account array",
                    )
                    kind, _ = self.array(base)
                    arg = (
                        self.expr(parse(rhs), kind) if action == "push" else self.index(parse(rhs))
                    )
                    statements.append(Statement(line, action, base, arg))
                    writes.append(base)
                elif re.match(r"(?:log_text|log_program_id|log_ascii8)\s*\(", s):
                    node = parse(s)
                    check(not signature and not bounds and not selected and isinstance(node, ast.Call)
                          and isinstance(node.func, ast.Name) and not node.keywords,
                          "expected terminal logging call")
                    if node.func.id == "log_ascii8":
                        check(len(node.args) == 3 and isinstance(node.args[1], ast.Name)
                              and all(isinstance(x, ast.Constant) and isinstance(x.value, str)
                                      and len(x.value.encode()) <= 120 for x in node.args[::2])
                              and self.expr(node.args[1]).kind == "u64", "expected literal, u64 input, literal")
                    elif node.func.id == "log_text":
                        check(len(node.args) == 1 and isinstance(node.args[0], ast.Constant)
                              and isinstance(node.args[0].value, str)
                              and 0 < len(node.args[0].value.encode()) <= 120,
                              "expected 1 to 120 literal UTF-8 bytes")
                    else:
                        check(node.func.id == "log_program_id" and not node.args, "expected log_program_id()")
                    statements.append(Statement(line, "terminal_log", value=Expr("effect", node)))
                elif re.match(r"log64\s*\(", s):
                    node = parse(s)
                    check(not signature and not scopes and not bounds and len(rows) >= 2
                          and line == rows[-2][0] and rows[-1][1] == "accept",
                          "log64 must immediately precede accept at entry")
                    check(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                          and node.func.id == "log64" and not node.keywords and len(node.args) == 5,
                          "expected log64 with five unsigned words")
                    args = tuple(self.expr(arg) for arg in node.args)
                    check(all(arg.kind in ("u8", "u16", "u32", "u64") for arg in args),
                          "log64 requires unsigned words through u64")
                    statements.append(Statement(line, "log64", value=Expr("effect", node, args)))
                elif re.match(r"zero_tail\s*\(", s):
                    node = parse(s)
                    check(not signature and not bounds and isinstance(node, ast.Call)
                          and isinstance(node.func, ast.Name) and node.func.id == "zero_tail"
                          and len(node.args) == 1 and not node.keywords
                          and isinstance(node.args[0], ast.Name), "expected zero_tail(account) at entry")
                    name = node.args[0].id
                    role = roles.get(name)
                    check(role and role.owned and role.writable and role.layout in ("prefix", "grow")
                          and name in mutable, "zero_tail requires a writable owned prefix or grow layout")
                    statements.append(Statement(line, "zero_tail", name))
                    writes.append(name)
                elif s.startswith(("store64(", STORE_U8 + "(")):
                    byte = s.startswith(STORE_U8)
                    node = parse(s)
                    check(
                        signature is None
                        and isinstance(node, ast.Call)
                        and ast.unparse(node.func) == (STORE_U8 if byte else "store64")
                        and not node.keywords
                        and len(node.args) == 3,
                        "expected store64(region, offset, value)",
                    )
                    destination = node.args[0]
                    path = ast.unparse(destination)
                    suffix = isinstance(destination, ast.Call)
                    if byte:
                        check(not suffix, "expected a fixed byte destination")
                    if suffix:
                        check(isinstance(destination.func, ast.Name) and destination.func.id == "tail"
                              and not destination.keywords and len(destination.args) == 1
                              and isinstance(destination.args[0], ast.Name), "expected tail(account)")
                        root = destination.args[0].id
                    else:
                        root = path.split(".")[0]
                    role = self.context[0].get(root)
                    check(role and role.owned and role.writable and root in mutable,
                          "expected writable owned region")
                    if suffix:
                        check(role.layout in ("prefix", "grow"), "tail requires a prefix or grow account")
                    else:
                        check(re.fullmatch("opaque[0-9]+", self.lookup(path)),
                              "expected writable owned opaque region")
                    args = (self.expr(node.args[1], "u64"), self.expr(node.args[2], "u8" if byte else "u64"))
                    statements.append(Statement(line, "store8" if byte else "store64", path, Expr("region", node, args)))
                    writes.append(root if suffix else path)
                elif re.match(r"close_owned\s*\(", s):
                    call = parse(s)
                    check(not signature and not scopes and not bounds and len(rows) >= 2
                          and line == rows[-2][0] and rows[-1][1] == "accept",
                          "close_owned must immediately precede accept at entry")
                    check(isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                          and call.func.id == "close_owned" and not call.keywords
                          and len(call.args) == 4 and all(isinstance(a, ast.Name) for a in call.args[:3]),
                          "expected close_owned(source, recipient, signer, source.authority)")
                    src, dst, signer = (a.id for a in call.args[:3])
                    key = call.args[3]
                    check(len({src, dst, signer}) == 3 and {src, dst, signer} <= roles.keys()
                          and roles[signer].signer and roles[src].layout == "prefix"
                          and all(roles[k].owned and roles[k].writable for k in (src, dst)),
                          "close_owned needs a writable owned prefix, writable owned recipient and distinct signer")
                    check(isinstance(key, ast.Attribute) and isinstance(key.value, ast.Name)
                          and key.value.id == src and key.attr not in ("key", "owner")
                          and self.lookup(ast.unparse(key)) == "pubkey",
                          "close_owned requires a stored source pubkey field")
                    check(not any(w.partition(".")[0] == src for w in writes)
                          and not any(t.op in ("create_pda", "move_lamports", "close", "close_pda", "invoke")
                                      for t in statements), "effect before close_owned")
                    writes.extend((src, dst))
                    statements.append(Statement(line, "close_owned", src, Expr("effect", call)))
                elif s.startswith(("create_pda(", "close_pda(", "close(", "move_lamports(")):
                    check(not signature and not bounds, "account effect in function or loop")
                    call = parse(s)
                    check(isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                          and not call.keywords, "expected account effect")
                    action = call.func.id
                    bound_close = action == "close" and len(call.args) == 3
                    token_create = action == "create_pda" and len(call.args) == 6
                    check((bound_close or token_create or len(call.args) in
                           {"create_pda": (3, 4), "close": (2,), "close_pda": (2,), "move_lamports": (3,)}[action])
                          and all(isinstance(a, ast.Name) for a in call.args[:2]), "invalid account effect")
                    src, dst = [a.id for a in call.args[:2]]
                    check(src in roles and dst in roles and src != dst and roles[src].writable
                          and roles[dst].writable, "expected distinct writable accounts")
                    children = ()
                    if token_create:
                        from .token_pda import check_source
                        check(not scopes and not self.uncreated, "token creation requires entry scope")
                        check_source(call, roles, self.callees, pdas, rows, line)
                    elif action == "create_pda":
                        check(not scopes and roles[src].signer and dst in self.uncreated and dst in pdas
                              and not pdas[dst].external, "expected fresh local PDA and signer payer")
                        check(all(isinstance(a, ast.Name) for a in call.args[2:]), "expected System and Rent")
                        check(self.callees.get(call.args[2].id) == bytes(32), "expected System and Rent")
                        if len(call.args) == 4:
                            rent = call.args[3].id
                            check(rent in roles and roles[rent].layout == "rentvar", "expected System and Rent")
                        self.uncreated.remove(dst)
                    else:
                        check(roles[src].owned and dst not in self.uncreated, "expected owned source")
                        if action == "move_lamports":
                            amount = call.args[2]
                            check((isinstance(amount, ast.Name) and self.env.get(amount.id) == "u64"
                                   and amount.id not in mutable)
                                  or (isinstance(amount, ast.Attribute) and isinstance(amount.value, ast.Name)
                                      and amount.value.id in roles), "expected immutable u64 or account field")
                            children = (self.expr(amount, "u64"),)
                        elif bound_close:
                            key = call.args[2]
                            public = isinstance(key, ast.Call)
                            bounty = False
                            if public:
                                check(isinstance(key.func, ast.Name) and key.func.id in ("public_refund", "public_bounty")
                                      and not key.keywords and len(key.args) == 1,
                                      "expected public_refund(source.field) or public_bounty(source.flag)")
                                bounty = key.func.id == "public_bounty"
                                key = key.args[0]
                            check(not scopes and rows[-1][1] == "accept" and
                                  (line == rows[-2][0] or (len(rows) >= 3 and line == rows[-3][0]
                                                           and re.match(r"log64\s*\(", rows[-2][1]))),
                                  "stored-key close must be terminal at entry")
                            check(not roles[src].layout and not roles[src].runtime_data
                                  and (roles[dst].signer or public) and not roles[dst].layout,
                                  "stored-key close requires fixed source and signed recipient or public_refund")
                            check(isinstance(key, ast.Attribute) and isinstance(key.value, ast.Name)
                                  and key.value.id == src and key.attr not in ("key", "owner")
                                  and self.lookup(ast.unparse(key)) == ("u8" if bounty else "pubkey"),
                                  "public_bounty requires a stored source u8 field" if bounty else
                                  "close requires a stored source pubkey field")
                            check(not writes and not any(t.op == "invoke" for t in statements)
                                  and not any(role.layout == "grow" for role in roles.values()),
                                  "effect before stored-key close")
                        else:
                            check(roles[src].signer if action == "close" else
                                  (src in pdas and not pdas[src].external), "missing close authority")
                    writes.extend((src, dst))
                    statements.append(Statement(line, action, src, Expr("effect", call, children)))
                elif s.startswith("invoke("):
                    check(signature is None, "effect in scalar function")
                    effect = invocation(parse(s), line, *self.context, self.lookup)
                    check(not any(name in self.uncreated or name in self.group and name not in self.env
                                  for name, _, _ in effect.metas), "unavailable CPI account")
                    self.effects.append(effect)
                    statements.append(Statement(line, "invoke", value=Expr("effect", effect.node)))
                elif view:
                    name, base, lo, hi = view.groups()
                    check(ident(name) not in self.env and name not in self.group, "duplicate slice")
                    kind, cap = self.array(base)
                    interval = Expr(
                        "range", parse(base), (self.index(parse(lo)), self.index(parse(hi)))
                    )
                    self.env[name] = f"{kind}[{cap}]"
                    if base.split(".")[0] in mutable:
                        mutable.add(name)
                    statements.append(Statement(line, "slice", name, interval))
                elif store:
                    base, index, rhs = store.groups()
                    check(base.split(".")[0] in mutable, "immutable array")
                    cap = self.key_span(base)
                    if cap:
                        role = roles.get(base.split(".")[0])
                        check(not signature and role and (role.owned or role.layout == "fresh"),
                              "expected writable owned pubkey array")
                        idx = self.key_index(parse(index), cap)
                        statements.append(Statement(line, "indexed", base, self.key_operand(parse(rhs)), index=idx))
                        writes.append(base)
                        continue
                    kind, _ = self.array(base)
                    statements.append(
                        Statement(
                            line,
                            "indexed",
                            base,
                            self.expr(parse(rhs), kind),
                            index=self.index(parse(index)),
                        )
                    )
                    writes.append(base)
                elif op in ("end", "done", "else"):
                    check(s == op and scopes, "unexpected block end")
                    tag, self.env, mutable = scopes.pop()
                    if tag == "for":
                        bounds.pop()
                    check(
                        tag
                        in (
                            ("for",)
                            if op == "done"
                            else ("if",)
                            if op == "else"
                            else ("if", "else")
                        ),
                        "incorrect scope",
                    )
                    if op == "else":
                        scopes.append(("else", self.env.copy(), mutable.copy()))
                    statements.append(Statement(line, op))
                elif op in ("if", "require", "while"):
                    cond, sep, error = s[len(op) :].strip().partition(" else ")
                    limit = None
                    if op == "while":
                        cond, marker, raw = cond.rpartition(" limit ")
                        check(marker and re.fullmatch(r"[1-9][0-9]{0,9}", raw), "while needs a positive literal limit")
                        limit = int(raw)
                        product = (limit + 1) * (bounds[-1] if bounds else 1)
                        check(product < 2**31 and len(bounds) < 8, "while limit or nesting exceeded")
                        bounds.append(product)
                    check(
                        not sep or op == "require" and error.isdecimal() and int(error) >= 16,
                        "invalid error code",
                    )
                    n = parse(cond)
                    check(
                        isinstance(n, ast.Compare)
                        and len(n.ops) == 1
                        and isinstance(
                            n.ops[0], (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)
                        ),
                        "expected integer comparison",
                    )
                    right = n.comparators[0]
                    t = self.infer(n.left) or self.infer(right) or "u64"
                    if op == "while":
                        check(t in INTS and t not in ("u256", "i256"), "while expects integer comparison up to 128 bits")
                    if t == "pubkey":
                        check(
                            isinstance(n.ops[0], (ast.Eq, ast.NotEq)),
                            "expected key equality",
                        )
                        statements.append(
                            Statement(line, op, value=Expr("keytest", n, (
                                self.key_operand(n.left), self.key_operand(right))), error=error)
                        )
                        if op == "if":
                            scopes.append(("if", self.env.copy(), mutable.copy()))
                        continue
                    check(t in INTS, "expected scalar comparison")
                    value = Expr("bool", n, (self.expr(n.left, t), self.expr(right, t)))
                    statements.append(Statement(line, op, value=value, error=error, limit=limit))
                    if op == "while":
                        scopes.append(("for", self.env.copy(), mutable.copy()))
                    if op == "if":
                        scopes.append(("if", self.env.copy(), mutable.copy()))
                elif op == "for":
                    length = re.fullmatch(r"for (\w+) in 0\.\.len\(([\w.]+)\)", s)
                    if length and length[2] in roles and roles[length[2]].remaining == "group":
                        name, base = length.groups()
                        repeatable = all(roles[k].owned for k in self.group)
                        check(not signature and not scopes and (not group_used or repeatable),
                              "expected one top-level group loop")
                        check(ident(name) not in self.env and name not in self.group, "invalid group counter")
                        for derivation in pdas.values():
                            if derivation.account not in self.group:
                                continue
                            check(derivation.external, "group requires external PDA")
                            for seed in derivation.seeds:
                                node = parse(seed)
                                if isinstance(node, ast.Call) and ast.unparse(node.func) == "select_key":
                                    check(len(node.args) == 3 and isinstance(node.args[0], ast.Name)
                                          and self.lookup(node.args[0].id) == "u64" and node.args[0].id not in mutable,
                                          "expected immutable u64 selector")
                        cap = roles[base].capacity
                        bounds.append(cap)
                        scopes.append(("for", self.env.copy(), mutable.copy()))
                        for member in self.group:
                            check(member not in self.env, "group member shadows name")
                            self.env[member] = "@" + member
                            if roles[member].owned:
                                mutable.add(member)
                        self.env[name] = "u64"
                        statements.append(Statement(line, "group", name, self.expr(parse(f"len({base})")), limit=cap))
                        group_used = True
                        continue
                    if length:
                        cap = self.array(length[2])[1]
                        s = f"for {length[1]} in 0..len({length[2]}) limit {cap}"
                    m = re.fullmatch(
                        r"for (\w+) in 0\.\.([\w.]+|len\([\w.]+\))(?: limit (\d+))?", s
                    )
                    check(m and ident(m[1]) not in self.env, "invalid loop")
                    literal = m[2].isdecimal()
                    check(literal == (m[3] is None), "runtime bound needs limit")
                    cap = int(m[3] or m[2])
                    stop = self.expr(parse(m[2]))
                    check(stop.kind.startswith("u"), "unsigned bound required")
                    product = cap * (bounds[-1] if bounds else 1)
                    check(
                        1 <= product <= 65535 and len(bounds) < 8, "loop bound or nesting exceeded"
                    )
                    bounds.append(product)
                    scopes.append(("for", self.env.copy(), mutable.copy()))
                    self.env[m[1]] = "u64"
                    statements.append(
                        Statement(line, op, m[1], stop, limit=None if literal else cap)
                    )
                elif op == "break":
                    # Bounds are local to this body, including when a call is inlined.
                    check(s == "break" and bounds, "break requires an enclosing loop and no operands")
                    statements.append(Statement(line, op))
                elif op == "return":
                    check(
                        signature and signature.result and not scopes and line == rows[-1][0],
                        "expected terminal return",
                    )
                    statements.append(
                        Statement(line, op, value=self.expr(parse(s[7:]), signature.result))
                    )
                elif op == "validate_pda" and "=" not in s:
                    name = s[len(op):].strip()
                    check(signature is None and not scopes and name in self.context[2]
                          and not any((t.op == "store" and "." in t.target)
                                      or (t.op == op and t.target == name)
                                      or t.op in ("zero_tail", "store64", "store8", "indexed", "push", "truncate", "invoke",
                                                  "create_pda", "move_lamports", "close", "close_pda", "method", "with") for t in statements),
                          "validate_pda needs a declared PDA, once at entry scope before writes or calls")
                    statements.append(Statement(line, op, name))
                elif op == "accept":
                    check(
                        s == "accept" and not signature and not scopes and line == rows[-1][0],
                        "unexpected accept",
                    )
                    statements.append(Statement(line, op))
                else:
                    m = re.fullmatch(r"(?:(let|var) )?([\w.]+)(?:\s*:\s*(\w+))?\s*=\s*(.+)", s)
                    check(m, "invalid statement " + s)
                    mode, name, kind, rhs = m.groups()
                    if mode:
                        check(ident(name) not in self.env and name not in INTS and (signature or name not in self.group), "duplicate local")
                        value = self.expr(parse(rhs), kind)
                        check(value.kind in INTS or (mode == "let" and self.copyable_record(value.kind)),
                              "expected scalar or immutable record result")
                        self.env[name] = value.kind
                        if mode == "var":
                            mutable.add(name)
                    else:
                        check(
                            not kind and name not in protected and name.split(".")[0] in mutable,
                            "cannot write immutable " + name,
                        )
                        check(not (name.count(".") == 1 and name.endswith((".is_signer", ".is_writable"))
                                   and name.split(".")[0] in self.context[0]), "read-only account flag")
                        root, _, attr = name.partition(".")
                        check(not (root in roles and attr in ("lamports", "size")), "read-only account property")
                        check(root not in roles or not attr or roles[root].owned or roles[root].layout == "fresh",
                              "field writes require program ownership")
                        check(self.lookup(name) in INTS | {"pubkey"}, "expected scalar field")
                        if self.lookup(name) == "pubkey":
                            root, _, field = name.partition(".")
                            role = self.context[0].get(root)
                            node = parse(rhs)
                            clear = zero_key_literal(node) and (None, "zero_key") not in self.signatures
                            check(
                                role and (role.owned or role.layout == "fresh") and field not in ("owner", "key")
                                and (clear or isinstance(node, (ast.Attribute, ast.Name, ast.Subscript))),
                                "expected writable owned pubkey assignment",
                            )
                            value = Expr("pubkey", node) if clear else self.key_operand(node)
                        else:
                            value = self.expr(parse(rhs), self.lookup(name))
                        writes.append(loan_target.get(root, root) + name[len(root):])
                    statements.append(Statement(line, mode or "store", name, value))
            check(not scopes, "unclosed block")
            if signature and signature.result:
                check(statements and statements[-1].op == "return", "missing return")
            if not signature:
                check(not self.group or group_used, "missing group traversal")
                check(not self.uncreated, "uninitialized fresh account")
                check(statements and statements[-1].op == "accept", "missing accept")
        except (ValueError, SyntaxError, RecursionError) as e:
            raise ValueError(f"semantic line {line}: {e}") from e
        return Body(signature, tuple(statements), tuple(writes))

    def verify_graph(self):
        depths = {}

        def visit(key, path):
            check(key not in path and len(path) < 16, "recursive or excessive call depth")
            if key not in depths:
                depths[key] = 1 + max(
                    (visit(child, path | {key}) for child in self.edges[key]), default=0
                )
            return depths[key]

        for key in self.edges:
            check(visit(key, set()) <= 16, "excessive call depth")


@dataclass(frozen=True)
class Declaration:
    prefix: tuple
    fields: tuple


@dataclass(frozen=True)
class Analysis:
    functions: tuple
    entry: Body | None
    fallback: tuple
    borrows: tuple
    declarations: tuple
    native: tuple
    records: tuple
    roles: tuple
    derivations: tuple
    invocations: tuple


def account_role(root, flags, declared, roles):
    """Check layout-specific privileges without consulting an ABI offset."""
    attrs = set(flags)
    layout = binding = remaining = ""
    capacity = 0
    if flags[:1] in (("pinned",), ("alias",)):
        check(not declared and len(flags) == 2, "invalid pinned account or alias")
        layout, binding = flags
        if layout == "pinned":
            address(ast.literal_eval(binding))
        else:
            check(binding in roles and roles[binding].layout != "alias", "expected earlier full account")
        attrs = set()
    elif flags[:1] == ("remaining",):
        owned_group = len(flags) == 5 and flags[1] == "group" and flags[-1] == "owned"
        check(bool(declared) == owned_group and len(flags) >= 3 and flags[2].isdecimal()
              and 1 <= int(flags[2]) <= (255 if owned_group or flags[1] == "lookup" else 16),
              "invalid remaining account count")
        remaining, capacity = flags[1], int(flags[2])
        if remaining == "group":
            check(len(flags) >= 5 and len(flags) % 2 == 1, "invalid account group")
        else:
            check(len(flags) == 3 and remaining in {"signers", "readonly", "writable", "lookup"},
                  "invalid remaining account permissions")
        attrs = set()
    elif len(flags) >= 2 and flags[-2] in {"token_any", "mint_any"}:
        layout, binding = flags[-2:]
        attrs = set(flags[:-2])
        allowed = {"mut", "allow_frozen"} if layout == "token_any" else {"mut"}
        check(not declared and len(attrs) == len(flags)-2 and attrs <= allowed,
              "invalid token interface permission")
    else:
        check(len(attrs) == len(flags) and attrs <= ACCOUNT_FLAGS, "invalid account flags")
        for kind, permitted in (
            ("prefix", {"owned", "mut", "signer"}),
            ("grow", {"owned", "mut", "signer"}),
            ("fresh", {"mut"}),
            ("token", {"mut", "signer", "allow_frozen"}),
            ("token2022", {"mut", "signer", "allow_frozen"}),
            ("mint2022", {"mut"}), ("clockvar", set()), ("rentvar", set()),
        ):
            if kind in attrs:
                check(attrs - {kind} <= permitted, "invalid " + kind + " layout")
                check(bool(declared) == (kind in {"prefix", "grow", "fresh"}),
                      "wrong fields for " + kind + " layout")
                layout = kind
        check("grow" not in attrs or {"owned", "mut"} <= attrs, "grow needs owned mutable layout")
        check("fresh" not in attrs or "mut" in attrs, "fresh requires writable account")
        check("allow_frozen" not in attrs or layout in ("token", "token2022"),
              "allow_frozen requires token layout")
    return AccountRole(
        root, "mut" in attrs, "signer" in attrs, "owned" in attrs,
        layout in ("token", "token2022", "token_any"), runtime_data="runtime_data" in attrs,
        layout=layout, binding=binding, remaining=remaining, capacity=capacity,
    )


def analyze(source, strict=True, *, byte_stores=False):
    from .codec import MAX_SOURCE

    check(len(source) <= MAX_SOURCE, "source too large")
    if "__rbi_view_" in source:
        check("__rbi_view_" not in re.sub(r"#.*", "", source), "reserved record expression")
    from .record_views import expand
    expanded = expand(source, byte_stores=byte_stores)
    strict = strict or expanded != source or bool(re.search(r"(?m)^\s*validate_pda\s+\w", source))
    source=expanded
    rows = [(i, s.partition("#")[0].strip()) for i, s in enumerate(source.splitlines(), 1)]
    rows = [(i, s) for i, s in rows if s]
    # Do not let block expansion move an exit into a caller's loop.
    strict = strict or any(s.split()[0] in ("break", "while", "lookup", "endlookup")
                           or re.match(r"invoke\s*\(.*\b(?:sign_again|sign_with|read_again|keccak256)\s*\(", s)
                           or re.match(r"close\s*\(\s*\w+\s*,\s*\w+\s*,", s)
                           or re.match(r"(?:(?:close_owned|zero_tail|log64)\s*\(|store64\s*\(\s*tail\s*\()", s)
                           for _, s in rows)
    check(any(s == "checked integers" for _, s in rows), "expected checked integers")
    check(rows and re.fullmatch(r"program \w+", rows[0][1]), "missing program")
    declarations = [Declaration(("program", ident(rows[0][1].split()[1])), ())]
    records = {}
    defs = {}
    roles = {}
    targets = set()
    callees = {}
    group = {}
    tail = None
    pdas = {}
    env = {}
    mutable = set()
    fallback = set()
    borrows = []
    aliases = {}
    scoped = []
    entry = []
    pos = 0
    while pos < len(rows):
        line, s = rows[pos]
        pos += 1
        words = s.split()
        if words[0] == "program":
            check(pos == 1, "duplicate program")
            continue
        if s == "checked integers":
            continue
        if words[0] in ("fn", "native", "struct", "input", "account", "pda", "callee"):
            check(not entry, "late declaration")
        if words[0] == "struct":
            check(len(words) > 2 and all(p.count(":") == 1 for p in words[2:]), "malformed struct")
            fields = dict(p.split(":") for p in words[2:])
            check(
                len(fields) == len(words) - 2 and words[1] not in records,
                "duplicate struct or field",
            )
            check(ident(words[1]) not in INTS, "reserved struct name")
            for field, t in fields.items():
                ident(field)
                check(
                    t in INTS
                    or t == "pubkey"
                    or t in records
                    or (
                        t.partition("[")[0] in set(INTS) | {"pubkey"} | set(records)
                        and re.fullmatch(r"\w+\[(?:\w+<=)?\d+\]", t)
                    ),
                    "invalid record field",
                )
            records[words[1]] = fields
            # A lookup layout is decoded directly into a read-only account.
            # It never passes through the by-value record ABI.
            layout_only = False
            if "pubkey" in fields.values():
                uses = [row for n, row in rows if n != line and re.search(rf"\b{words[1]}\b", row)]
                layout_only = bool(uses) and all(
                    re.fullmatch(rf"lookup \w+ = \w+\[.+\] as {words[1]} else \d+", row)
                    for row in uses)
            if any(
                "256" in t or t == "pubkey" and not layout_only or "[" in t and t.split("[")[0] not in INTS
                for t in fields.values()
            ):
                fallback.add("extended record")
            continue
        if words[0] in ("fn", "native"):
            m = re.fullmatch(
                r"(native )?fn (?:(\w+)\.)?(\w+)\(([^()]*)\)(?:\s*->\s*(\w+))?(?:\s*=\s*(.+))?", s
            )
            check(m, f"invalid function at line {line}")
            native, owner, name, args, result, expr = m.groups()
            if owner and not expr:
                check(result is None, "mutable method cannot return a value")
            if result in records and not all(k in INTS and not k.endswith("256") for k in records[result].values()):
                fallback.add("record block ABI")
            if re.search(r"\b[iu]256\b", s):
                fallback.add("wide signature")
            params = [a.strip() for a in args.split(",")] if args.strip() else []
            if owner:
                check(
                    owner in records
                    and params
                    and params.pop(0) == ("self" if expr else "mut self"),
                    "invalid receiver",
                )
            sig = {}
            for param in params:
                k, _, kind = param.partition(":")
                k = k.strip()
                check(
                    ident(k) not in sig and k != "self" and kind.strip() in INTS,
                    "invalid parameter",
                )
                sig[k] = kind.strip()
            key = (owner, ident(name))
            check(
                key not in defs and name not in INTS | {"len", "mul_div_floor"},
                "duplicate or reserved function",
            )
            check(
                result in INTS or result in records or (owner and not expr and result is None),
                "invalid return type",
            )
            if native:
                check(
                    expr
                    and not owner
                    and 1 <= len(sig) <= 4
                    and result in ("u64", "i128", "u128")
                    and set(sig.values()) == {result}
                    and (result == "u64" or len(sig) <= 2),
                    "invalid native signature",
                )
            start = pos
            if expr:
                body = [(line, "return " + expr)]
            else:
                while pos < len(rows) and rows[pos][1] != "endfn":
                    pos += 1
                check(pos < len(rows), "missing endfn")
                body = rows[start:pos]
                if any(re.search(r"\b[iu]256\b", text) for _, text in body):
                    fallback.add("wide declaration")
                pos += 1
            defs[key] = (
                Signature(owner, name, tuple(sig.items()), result, line),
                body,
                bool(owner and not expr),
                bool(native),
            )
            continue
        if words[0] in ("input", "account"):
            acc = words[0] == "account"
            declared = re.findall(r"(\w+)\s*:\s*([\w\[\]<=]+)", s)
            prefix = tuple(re.sub(r"\w+\s*:\s*[\w\[\]<=]+", "", s).split())
            if acc:
                check(len(words) > 1, "missing account name")
                root = ident(words[1])
                flags = prefix[2:]
                if "grow" in flags:
                    grow_at = flags.index("grow")+1
                    if flags[grow_at:grow_at+1] == ("from",):
                        check(grow_at+1 < len(flags) and flags[grow_at+1].isdecimal()
                              and int(flags[grow_at+1]) < 10240, "expected original byte length")
                        flags = flags[:grow_at]+flags[grow_at+2:]
                runtime_data = runtime_data_modifier(flags)
                if runtime_data:
                    check_runtime_data(set(flags), declared)
                check(not tail, "remaining accounts must be last")
                role = account_role(root, flags, declared, roles)
                roles[root] = role
                if role.writable and (role.owned or role.layout == "fresh"):
                    mutable.add(root)
                if role.remaining:
                    tail = root
                if role.remaining == "group":
                    for field, mode in zip(flags[3::2], flags[4::2]):
                        check(ident(field) not in roles and field not in env and field not in targets
                              and (mode in {"readonly", "writable", "token_write"}
                                   or mode == "owned" and declared), "invalid group role")
                        group[field] = root
                        roles[field] = AccountRole(field, mode != "readonly", False, mode == "owned",
                                                   mode == "token_write", layout="member", binding=root)
                        records["@" + field] = {}
                fields = {}
                check(root not in env and root not in targets, "duplicate account")
                env[root] = "@" + root
                records["@" + root] = fields
                if role.remaining == "group" and declared:
                    check(all(t in ("u8", "u16", "u32", "u64", "u128", "pubkey")
                              or re.fullmatch("opaque[1-9][0-9]*", t) for _, t in declared),
                          "expected flat owned group layout")
                    fields = records["@" + field]
            else:
                fields = env
            if not acc:
                check(prefix == ("input",), "invalid input declaration")
            declarations.append(Declaration(prefix, tuple(declared)))
            for name, kind in declared:
                check(name not in fields, "duplicate field")
                if re.fullmatch(r"opaque[1-9][0-9]*", kind):
                    check(acc and int(kind[6:]) <= MAX_ACCOUNT_DATA, "invalid opaque region")
                fields[name] = kind
                if (
                    kind != "pubkey"
                    and not re.fullmatch(r"opaque[1-9][0-9]*", kind)
                    and kind not in INTS
                    and kind not in records
                    and not (acc and re.fullmatch(r"\w+\[\d+\]", kind) and kind.partition("[")[0] in records
                             and all(t in INTS and not t.endswith("256") for t in records[kind.partition("[")[0]].values()))
                    and not re.fullmatch(r"pubkey\[\d+\]", kind)
                    and not re.fullmatch(r"[iu](?:8|16|32|64|128)\[(?:\w+<=)?\d+\]", kind)
                ):
                    fallback.add("aggregate or wide field")
            continue
        if words[0] in ("callee", "pda"):
            declarations.append(Declaration(tuple(words), ()))
            if words[0] == "callee":
                check(not tail and len(words) == 3 and ident(words[1]) not in targets, "invalid callee")
                targets.add(words[1])
                callees[words[1]] = None if words[2] == "token_interface" else address(ast.literal_eval(words[2]))
            else:
                d = derive(s, line)
                check(d.account not in pdas, "duplicate PDA")
                pdas[d.account] = d
            continue
        if words[0] in ("if", "for", "while"):
            scoped.append(aliases.copy())
        elif words[0] in ("end", "done", "else") and scoped:
            aliases = scoped[-1].copy()
            if words[0] != "else":
                scoped.pop()
        view = re.fullmatch(r"slice (\w+) = ([\w.]+)\[.+", s)
        if view:
            aliases[view[1]] = aliases.get(view[2], view[2])
        if words[0] == "with":
            m = re.fullmatch(r"with mut ([\w.]+)\[(.+)\] as (\w+)", s)
            check(m and m[1].split(".")[0] in mutable, "mutable borrow needs writable account")
            check(m[3] not in env and m[3] not in mutable, "borrow shadows account or input")
            check(m[3] not in aliases, "borrow shadows view")
            end = pos
            while end < len(rows) and rows[end][1] != "endwith":
                check(not re.search(r"(?<![\w.])"+re.escape(m[1])+r"\b", rows[end][1])
                      and not rows[end][1].startswith("with "), "overlapping record borrow")
                for alias, base in aliases.items():
                    check(
                        base != m[1]
                        or not re.search(r"\b" + re.escape(alias) + r"\b", rows[end][1]),
                        "overlapping view during exclusive borrow",
                    )
                check(
                    not re.search(
                        r"\b(?:invoke|zero_tail|store64|__rbi_view_store8|push|truncate|create_pda|close_pda|close|close_owned|move_lamports)\s*\(",
                        rows[end][1],
                    ),
                    "effect during exclusive borrow",
                )
                end += 1
            check(end < len(rows), "unclosed borrow")
            borrows.append((line, rows[end][0], m[1], m[3]))

        entry.append((line, s))
    if borrows:
        check(not any("rbblock_" in s for _, s in rows), "reserved internal record backing prefix")
    if any(role.runtime_data for role in roles.values()):
        check(not fallback and not targets and all(
            set(d.prefix[2:]) <= PLAIN_DATA_FLAGS
            for d in declarations if d.prefix[0] == "account"
        ), "runtime_data requires plain checked accounts")
        check(not any(re.search(r"\b(?:invoke|log64|push|truncate|create_pda|close|close_pda|close_owned|move_lamports)\s*\(", s) for _, s in entry),
              "runtime_data permits data-only effects")
    for d in pdas.values():
        if d.seeds[-1].startswith("explicit_bump("):
            bump = ast.parse(d.seeds[-1], mode="eval").body
            check(len(bump.args) == 1 and not bump.keywords, "expected explicit_bump(u8)")
            value = bump.args[0]
            if isinstance(value, ast.Attribute):
                role = roles.get(ast.unparse(value.value))
                check(role and role.owned and records["@" + role.name].get(value.attr) == "u8",
                      "expected owned u8 bump field")
            else:
                # At declaration time env contains only inputs and account roots.
                check(isinstance(value, ast.Name) and env.get(value.id) == "u8",
                      "expected explicit_bump(input_u8)")
    if not fallback:
        for root, role in roles.items():
            fields = records["@" + root]
            if role.remaining:
                continue
            if role.layout in ("token_any", "mint_any"):
                check(callees.get(role.binding, False) is None, "expected token interface callee")
            if role.layout == "clockvar":
                fields["unix_timestamp"] = "i64"
            if role.layout == "rentvar":
                fields["per_byte"] = "u64"
            if role.layout in ("mint2022", "mint_any"):
                fields.update(supply="u64", decimals="u8")
            for prop in ("size", "lamports"):
                check(prop not in fields, "reserved account property")
                fields[prop] = "u64"
            for flag in ("is_signer","is_writable"):
                check(flag not in fields,"reserved account property")
                fields[flag]="u8"
            for attr in ("key", "owner"):
                check(attr not in fields, "reserved account property")
                fields[attr] = "pubkey"
            if role.token:
                fields.update(
                    {
                        "balance": "u64",
                        "mint": "pubkey",
                        "authority": "pubkey",
                        "delegate": "pubkey",
                        "delegated_amount": "u64",
                        "delegate_option": "u32",
                        "close_authority_option": "u32",
                    }
                )
        for d in pdas.values():
            root, _, member = d.account.partition(".")
            check(root in roles, "unknown PDA account")
            check(not roles[root].remaining and roles[root].layout != "alias", "invalid PDA account role")
            if member:
                check(records["@" + root].get(member) == "pubkey", "PDA field must be pubkey")
        for t in targets:
            check(t not in env, "duplicate callee name")
            env[t] = "@" + t
            records["@" + t] = {"key": "pubkey"}
    analyzer = Analyzer(records, {k: d[0] for k, d in defs.items()})
    analyzer.effects = []
    analyzer.context = (roles, targets, pdas)
    analyzer.callees = callees
    analyzer.group = group
    functions = tuple(
        analyzer.body(body, sig, method=method) for sig, body, method, native in defs.values()
    )
    analyzer.verify_graph()
    native_depths = {}
    for (key, (_, _, _, native)), function in zip(defs.items(), functions):
        if native:
            tree = function.statements[0].value.node
            check(
                all(
                    isinstance(n, (ast.Name, ast.Load, ast.Call, ast.BinOp, *OPS, ast.Constant))
                    or (function.signature.result in ("u128", "i128")
                        and isinstance(n, (ast.UnaryOp, ast.USub)))
                    for n in ast.walk(tree)
                ),
                "unsupported native expression",
            )
            check(
                all(
                    isinstance(n.func, ast.Name) and (None, n.func.id) in native_depths
                    for n in ast.walk(tree)
                    if isinstance(n, ast.Call)
                ),
                "expected earlier native dependency",
            )
            children = analyzer.edges[key]
            check(all(k in native_depths for k in children), "expected earlier native dependency")
            native_depths[key] = 1 + max((native_depths[k] for k in children), default=0)
            check(native_depths[key] <= 8, "native depth exceeds eight")
    if strict:
        check(not fallback, "requires existing lowering: " + ", ".join(sorted(fallback)))
    body = None if fallback else analyzer.body(entry, inputs=env, writable=mutable)
    return Analysis(
        functions,
        body,
        tuple(sorted(fallback)),
        tuple(borrows),
        tuple(declarations),
        tuple(k[1] for k in native_depths),
        tuple((n, tuple(fields.items())) for n, fields in records.items() if not n.startswith("@")),
        tuple(roles.values()),
        tuple(pdas.values()),
        tuple(analyzer.effects),
    )
