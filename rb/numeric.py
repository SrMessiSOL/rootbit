"""Checked scalar lowering into the existing v4 IR. Physical limbs are unsigned."""

import ast
import re
from typing import NamedTuple
from .language import check, ident
from .wide import M, limb_op
from .codec import MAX_SOURCE
from .record_views import READ_I128, WRITE_I128
from .semantics import entry_query

TYPES = {s + str(n) for s in "iu" for n in (8, 16, 32, 64, 128)}
MARK = "__rbi_"
OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Mod: "%"}
CMP = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}


class Value(NamedTuple):
    kind: str
    lo: str
    hi: str = "0"
    neg: str = "0"


def width(t):
    return int(t[1:])


SIGN = 1 << 63


def _word_entry(analysis):
    """Use one representation throughout a direct, typed scalar handler."""
    if analysis.functions or analysis.records:
        return False

    def supported(expr):
        if expr is None:
            return True
        node = expr.node
        if expr.kind == "i64":
            if isinstance(node, ast.BinOp):
                return isinstance(node.op, (ast.Add, ast.Sub)) and all(map(supported, expr.children))
            # A negative literal already has a checked signed value. Negating a
            # runtime operand requires a separate MIN check and stays generic.
            return not expr.children and isinstance(node, (ast.Name, ast.Attribute, ast.Constant, ast.UnaryOp))
        if any(child.kind == "i64" for child in expr.children):
            if not (isinstance(node, ast.Compare) or
                    isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "u64"):
                return False
        return all(map(supported, expr.children))

    # Effects have no numeric operands here. The semantic checker restricts
    # each invocation payload to exact-width u8, u64 and pubkey values.
    allowed = {"require", "if", "else", "end", "let", "var", "store", "accept",
               "create_pda", "close_pda", "invoke"}
    return all(s.op in allowed and s.index is None and supported(s.value)
               for s in analysis.entry.statements)


class Lower:
    def __init__(self):
        self.signed_word = False
        self.skip_quotient_zeros = False
        self.word_quotients = False
        self.fused_borrow = False
        self.out = []
        self.serial = 0
        self.types = {}
        self.locals = {}
        self.mutable = set()
        self.scopes = []
        self.layouts = {}

    def bind(self, expr, mutable=False):
        self.serial += 1
        check(self.serial <= 4096, "integer expansion limit")
        name = MARK + str(self.serial)
        self.out.append(("var " if mutable else "let ") + name + " = " + expr)
        return name

    def guard(self, cond):
        self.out.append(f"require {cond} else 11")

    def flag(self, cond):
        v = self.bind("0", True)
        self.out.extend([f"if {cond}", f"{v} = 1", "end"])
        return v

    def fitted(self, t, lo, hi="0", neg="0"):
        # Canonical zero has no sign, including a quotient rounded to zero.
        if neg != "0":
            neg = self.bind(f"({neg}) * {self.flag(f'({lo} | {hi}) != 0')}")
        n = width(t)
        if n <= 64 and hi != "0":
            self.guard(f"{hi} == 0")
            hi = "0"
        if t[0] == "u":
            if neg != "0":
                self.guard(f"{neg} == 0")
            if n < 64:
                self.guard(f"{lo} < {1 << n}")
            neg = "0"
        else:
            top = hi if n == 128 else lo
            sign = 1 << (min(n, 64) - 1)
            self.guard(f"{top} <= {sign - 1} + {neg}")
            if n == 128:
                self.out.append(f"if {top} == {sign}")
                self.guard(f"{lo} == 0")
                self.out.append("end")
        return Value(t, lo, hi, neg)

    def twos(self, t, lo, hi, neg):
        # Conditional two's complement is its own inverse. Never evaluate
        # 2^64, even for MIN or a zero low limb.
        if neg == "0":
            return lo, hi
        n = width(t)
        l = self.bind(lo, True)
        h = self.bind(hi, True) if n == 128 else "0"
        self.out.append(f"if {neg} != 0")
        if n == 128:
            self.out.extend(
                [
                    f"if {l} == 0",
                    f"{h} = {M} - {h} + 1",
                    "else",
                    f"{l} = {M} - {l} + 1",
                    f"{h} = {M} - {h}",
                    "end",
                ]
            )
        else:
            self.out.append(f"{l} = {(1 << n) - 1} - {l} + 1")
        self.out.append("end")
        return l, h

    def field(self, key, t):
        n = width(t)
        if n in (8, 64):
            return [(key, "u" + str(n))]
        return [
            (key + MARK + str(i), "u64" if n == 128 else "u8")
            for i in range(2 if n == 128 else n // 8)
        ]

    def read(self, key):
        if key in self.locals:
            return self.locals[key]
        check(key in self.types, f"unknown integer {key}")
        t = self.types[key]
        parts = [k for k, _ in self.field(key, t)]
        return self.unpack(t, parts)

    def unpack(self, t, parts):
        if self.signed_word and t == "i64":
            # Flipping the high bit maps wire x to x + 2**63 in signed order.
            return Value(t, f"({parts[0]} ^ {SIGN})")
        n = width(t)
        if n == 128:
            lo, hi = parts
        else:
            hi = "0"
            lo = (
                parts[0]
                if len(parts) == 1
                else self.bind(" + ".join(f"{k} * {1 << (8 * i)}" for i, k in enumerate(parts)))
            )
        if t[0] == "u":
            return Value(t, lo, hi)
        sign = self.flag(f"{hi if n == 128 else lo} >= {1 << (min(n, 64) - 1)}")
        return Value(t, *self.twos(t, lo, hi, sign), sign)

    def write(self, key, v):
        if key in self.locals:
            check(key in self.mutable, "cannot assign immutable integer")
            dest = self.locals[key]
            # Read all limbs before overwriting a possibly aliased local.
            pairs = [(d, self.bind(s)) for d, s in zip(dest[1:], v[1:]) if d != "0"]
            self.out.extend(f"{d} = {s}" for d, s in pairs)
            return
        check("." in key, "cannot assign input")
        self.pack(self.field(key, v.kind), v)

    def pack(self, parts, v):
        if self.signed_word and v.kind == "i64":
            self.out.append(f"{parts[0][0]} = {v.lo} ^ {SIGN}")
            return
        lo, hi = self.twos(*v)
        if width(v.kind) == 128:
            a, b = self.bind(lo), self.bind(hi)
            self.out.extend([f"{parts[0][0]} = {a}", f"{parts[1][0]} = {b}"])
        elif len(parts) == 1:
            self.out.append(f"{parts[0][0]} = {lo}")
        else:
            word = self.bind(lo)
            for i, (part, _) in enumerate(parts):
                self.out.append(f"{part} = ({word} / {1 << (8 * i)}) % 256")

    def order(self, a, b, signed=True):
        r = self.bind("1", True)

        def compare(x, y):
            self.out.extend(
                [f"if {x} < {y}", f"{r} = 0", "else", f"if {x} > {y}", f"{r} = 2", "end", "end"]
            )

        compare(a.lo, b.lo)
        if width(a.kind) == 128:
            compare(a.hi, b.hi)
        if signed and a.kind[0] == "i":
            self.out.extend(
                [
                    f"if {a.neg} != {b.neg}",
                    f"{r} = {b.neg} * 2",
                    "else",
                    f"if {a.neg} != 0",
                    f"{r} = 2 - {r}",
                    "end",
                    "end",
                ]
            )
        return r

    def unsigned(self, op, a, b):
        if width(a.kind) < 128:
            return self.bind(f"{a.lo} {OPS[type(op)]} {b.lo}"), "0"
        return limb_op(op, (a.lo, a.hi), (b.lo, b.hi), self.bind, self.out, self.guard)

    def binary(self, op, a, b):
        t = a.kind
        check(t == b.kind, "mixed integers require a checked conversion")
        check(type(op) in OPS, "expected + - * / or %")
        if self.signed_word and t == "i64":
            # E(x +/- y) = E(x) +/- (E(y) - SIGN). Both magnitudes fit,
            # including abs(MIN). The final unsigned operation is checked
            # over exactly the encoded signed range.
            check(type(op) in (ast.Add, ast.Sub), "unsupported signed word operation")
            result = self.bind("0", True)
            other = "-" if isinstance(op, ast.Add) else "+"
            self.out.extend([f"if {b.lo} >= {SIGN}",
                             f"{result} = {a.lo} {OPS[type(op)]} ({b.lo} - {SIGN})",
                             "else", f"{result} = {a.lo} {other} ({SIGN} - {b.lo})", "end"])
            return Value(t, result)
        if isinstance(op, (ast.Div, ast.Mod)):
            self.guard(f"({b.lo} | {b.hi}) != 0")
        if t[0] == "u":
            return self.fitted(t, *self.unsigned(op, a, b))
        if isinstance(op, (ast.Add, ast.Sub)):
            # Invert only the sign bit for subtraction. Negating MIN as
            # a separate checked expression would reject MIN - MIN.
            right = b.neg if isinstance(op, ast.Add) else self.bind(f"1 - {b.neg}")
            neg = self.bind(a.neg, True)
            lo = self.bind("0", True)
            hi = self.bind("0", True) if width(t) == 128 else "0"

            def put(pair):
                x, y = pair
                self.out.append(f"{lo} = {x}")
                if hi != "0":
                    self.out.append(f"{hi} = {y}")

            self.out.append(f"if {a.neg} == {right}")
            put(self.unsigned(ast.Add(), a, b))
            self.out.append("else")
            self.out.append(f"if {self.order(a, b, False)} == 0")
            put(self.unsigned(ast.Sub(), b, a))
            self.out.extend([f"{neg} = {right}", "else"])
            put(self.unsigned(ast.Sub(), a, b))
            self.out.extend(["end", "end"])
            return self.fitted(t, lo, hi, neg)
        if isinstance(op, ast.Mod):
            # Rust checked_rem rejects MIN % -1, just like checked_div.
            top = a.hi if width(t) == 128 else a.lo
            self.out.append(f"if {top} == {1 << (min(width(t), 64) - 1)}")
            self.out.append(f"if {b.neg} == 1")
            self.out.append(f"if {b.hi} == 0")
            self.guard(f"{b.lo} != 1")
            self.out.extend(["end", "end", "end"])
        neg = a.neg if isinstance(op, ast.Mod) else self.bind(f"{a.neg} ^ {b.neg}")
        return self.fitted(t, *self.unsigned(op, a, b), neg)

    def infer(self, n):
        if isinstance(n, (ast.Name, ast.Attribute)):
            return self.types.get(ast.unparse(n))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            return "u128" if n.func.id == "mul_div_floor" else n.func.id
        if isinstance(n, ast.UnaryOp):
            return self.infer(n.operand)
        if isinstance(n, ast.BinOp):
            return self.infer(n.left) or self.infer(n.right)
        return None

    def expr(self, n, t=None):
        t = t or self.infer(n) or "u64"
        if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=="mul_div_floor":
            from .fraction import ratio
            check(t=="u128" and len(n.args) in (3,4) and not n.keywords,"expected mul_div_floor(u128,u128,u128[,u128]) -> u128")
            return Value(t,*ratio(self,*(self.expr(arg,t) for arg in n.args)))
        check(t in TYPES, "expected integer type")
        if isinstance(n, (ast.Name, ast.Attribute)):
            v = self.read(ast.unparse(n))
            check(v.kind == t, "use an explicit integer conversion")
            return v
        if isinstance(n, ast.Call):
            check(
                isinstance(n.func, ast.Name)
                and n.func.id == t
                and len(n.args) == 1
                and not n.keywords,
                "expected checked conversion",
            )
            src = n.args[0]
            v = self.expr(src, self.infer(src) or t)
            return self.fitted(t, *v[1:])
        if isinstance(n, ast.BinOp):
            return self.binary(n.op, self.expr(n.left, t), self.expr(n.right, t))
        neg = isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub)
        if neg:
            n = n.operand
        if isinstance(n, ast.Constant):
            check(type(n.value) is int, "expected integer literal")
            x = n.value
            limit = 1 << (width(t) - int(t[0] == "i"))
            check(
                (not neg and x < limit) or (neg and t[0] == "i" and x <= limit),
                "integer literal out of range",
            )
            return Value(t, str(x & M), str(x >> 64), str(int(neg and x != 0)))
        if neg:
            v = self.expr(n, t)
            return self.fitted(t, v.lo, v.hi, self.bind(f"1 - {v.neg}"))
        raise ValueError("unsupported integer expression")

    field_types = TYPES

    def declare(self, line):
        prefix = line.split()[1] + "." if line.startswith("account ") else ""

        if prefix:
            for name in ("is_writable","is_signer"):
                self.types[prefix+name]="u8"
        def field(m):
            name, t = m.groups()
            key = prefix + name
            if t == "pubkey":
                return m[0]
            check(t in self.field_types and key not in self.types, "invalid or duplicate integer field")
            self.types[key] = t
            parts = self.field(name, t)
            self.layouts[key] = dict(type=t, fields=[prefix + p for p, _ in parts])
            return " ".join(p + ":" + k for p, k in parts)

        check("[" not in line, "typed scalar fields only")
        self.out.append(re.sub(r"\b(\w+)\s*:\s*(\w+)", field, line))

    def snapshot(self, v):
        """Evaluate a by-value method argument before mutating any field."""
        return Value(v.kind, self.bind(v.lo),
                     self.bind(v.hi) if width(v.kind) == 128 else "0",
                     self.bind(v.neg) if v.kind[0] == "i" else "0")

    def member_slots(self, path):
        base, index, fields = self.members[path]
        if fields:
            offset = fields.index(path.rsplit(".", 1)[1])
            index = self.binary(ast.Mult(), index, Value("u64", str(len(fields))))
            index = self.binary(ast.Add(), index, Value("u64", str(offset)))
        return self.address(self.view(base), self.bind(index.lo))

    def record_layout(self, decl):
        # Preserve existing ABI shapes without textual expansion of the body.
        fields = []
        for field, kind in decl.fields:
            spec = re.fullmatch(r"(\w+)\[(\d+)\]", kind)
            if not spec or spec[1] not in self.records:
                fields.append((field, kind))
                continue
            check(decl.prefix[0] == "account", "record array needs account")
            members = self.records[spec[1]]
            cap = int(spec[2])
            check(1 <= cap <= 64, "fixed record capacity outside 1..64")
            prefix = decl.prefix[1] + "."
            def backing(t):
                self.backing += 1
                name = "rbblock_" + str(self.backing)
                fields.append((name, t))
                return prefix + name
            if all(t == "u64" for t in members.values()) and cap * len(members) <= 1024:
                slots = [backing(f"u64[{cap * len(members)}]")]
                shape = "words"
            elif (cap >= 4 and all(t in TYPES and width(t) <= 64 for t in members.values())
                  and cap * sum(width(t)//8 for t in members.values()) <= 1024):
                slots = [backing(kind)]
                shape = "packed"
            else:
                slots = [backing(spec[1]) for _ in range(cap)]
                shape = "split"
            self.record_arrays[prefix + field] = shape, slots
        self.declare(" ".join((*decl.prefix, *(n+":"+t for n,t in fields))))

    def emit_sequence(self, statements, bodies):
        pos = 0
        while pos < len(statements):
            stmt = statements[pos]
            pos += 1
            if stmt.op == "with":
                end = pos
                while end < len(statements) and statements[end].op != "endwith":
                    end += 1
                check(end < len(statements), "missing borrow end")
                self.emit_typed(stmt, bodies, statements[pos:end])
                pos = end + 1
            else:
                self.emit_typed(stmt, bodies)
            check(len(self.out) <= 16384, "integer lowering too large")

    def emit_typed(self, stmt, bodies, borrowed=()):
        """Consume resolved scalar expressions without reparsing or inferring types."""
        from .typed_calls import Call
        def concrete(path, args=None):
            if path == "self" or path.startswith("self."):
                receiver = args.get("self") if args is not None else self.receiver
                if receiver:
                    return receiver + path[4:]
            return path

        def read_member(key, kind):
            if key in self.members:
                return self.unpack(kind,[self.bind(p) for p in self.member_slots(key)])
            return self.read(key)

        def value(expr, args=None):
            node=expr.node
            kind=expr.kind
            if isinstance(node,(ast.Name,ast.Attribute)):
                path=ast.unparse(node)
                key=concrete(path,args)
                if args is not None and path in args and path != "self":
                    return args[path]
                if kind in self.records:
                    return {field: read_member(key+"."+field,t) for field,t in self.records[kind].items()}
                return read_member(key,kind)
            if isinstance(node,ast.Subscript):
                v=self.view(concrete(ast.unparse(node.value),args))
                pos=self.bind(self.fitted("u64",*value(expr.children[0],args)[1:]).lo)
                return self.unpack(kind,[self.bind(p) for p in self.address(v,pos)])
            if isinstance(node,ast.BinOp):
                return self.binary(node.op,*(value(child,args) for child in expr.children))
            if isinstance(node,ast.Call):
                receiver=ast.unparse(node.func.value) if isinstance(node.func,ast.Attribute) else None
                # Qualified calls resolve through their receiver, even if a
                # method shares a spelling with an account intrinsic.
                name=None if receiver else node.func.id
                if name=="len":
                    base=concrete(ast.unparse(node.args[0]),args)
                    if self.group and base == self.group[0]:
                        return Value("u64", self.bind("group_count()"))
                    return Value("u64", self.view(base).length)
                query = entry_query(name, self.records, bodies)
                if query in ("wire8", "wire64", "rent_minimum"):
                    offset = value(expr.children[0], args).lo
                    return Value(kind, self.bind(f"{name}({offset})"))
                if name == "owned_by_key" or query in ("key_word", "wire_len"):
                    return Value(kind, self.bind(ast.unparse(node).replace("'", '"')))
                if name in ("key_at", "key_matches"):
                    offset = value(expr.children[0], args).lo
                    return Value(kind, self.bind(f"{name}({node.args[0].id}, {offset}, {node.args[2].id})"))
                if name in ("clock_slot", "clock_unix_timestamp"):
                    return self.unpack(kind, [self.bind(name + "()")])
                if name=="bump_of":return Value(kind,self.bind(ast.unparse(node)))
                if name=="is_zero":
                    offset=value(expr.children[0],args).lo
                    return Value(kind,self.bind(f"is_zero({node.args[0].id}, {offset}, {node.args[2].value})"))
                if name=="load128":
                    account=node.args[0].id
                    offset = value(expr.children[0], args).lo
                    if offset.isdecimal() and int(offset) <= M - 8:
                        upper = str(int(offset) + 8)
                    else:
                        offset = self.bind(offset)
                        upper = f"{offset} + 8"
                    lo=self.bind(f"load64({account}, {offset})")
                    hi=self.bind(f"load64({account}, {upper})")
                    return Value(kind,lo,hi)
                if name in ("load8", "load16", "load32", "load64", "data_len"):
                    offset=", "+value(expr.children[0],args).lo if expr.children else ""
                    return Value(kind,self.bind(f"{name}({node.args[0].id}{offset})"))
                if self.signed_word and name == "u64" and expr.children[0].kind == "i64":
                    operand, = expr.children
                    if isinstance(operand.node, ast.BinOp) and isinstance(operand.node.op, ast.Sub):
                        # Both biases cancel. Negative differences underflow.
                        # A nonnegative difference must still fit the inner i64.
                        a, b = (value(child, args) for child in operand.children)
                        delta = self.bind(f"{a.lo} - {b.lo}")
                        self.guard(f"{delta} < {SIGN}")
                        return Value(kind, delta)
                    return Value(kind, self.bind(f"{value(operand, args).lo} - {SIGN}"))
                operands=[value(child,args) for child in expr.children]
                if name == READ_I128:
                    v = operands[0]
                    return self.unpack("i128", (v.lo, v.hi))
                if name == WRITE_I128:
                    return Value("u128", *self.twos(*operands[0]))
                if name in self.records and receiver is None:
                    return dict(zip(self.records[name], operands, strict=True))
                if name=="mul_div_floor":
                    from .fraction import ratio
                    return Value(kind,*ratio(self,*operands))
                if name in TYPES:
                    return self.fitted(kind,*operands[0][1:])
                if receiver:
                    name=node.func.attr
                    receiver=concrete(receiver,args)
                owner=(self.types.get(receiver) or self.objects.get(receiver)) if receiver else None
                check(not receiver or owner is not None, "unknown record receiver")
                body=bodies[owner,name]
                if not receiver and name in self.native:
                    self.typed_calls.append(Call(body.signature,None,stmt.line,tuple(node.args)))
                    if body.signature.result in ("u128", "i128"):
                        from .wide_calls import invoke_source
                        return invoke_source(self, body.signature.result, name, operands)
                    args_text=", ".join(v.lo for v in operands)
                    return Value("u64",self.bind(f"__rbi_leaf_{name}({args_text})"))
                self.budget-=1
                check(self.budget>=0,"function budget exceeded")
                self.typed_calls.append(Call(body.signature,receiver,stmt.line,tuple(node.args)))
                method = body.signature.result is None
                if method or body.signature.result in self.records:
                    operands = [self.snapshot(v) for v in operands]
                bound={k:v for (k,_),v in zip(body.signature.parameters,operands,strict=True)}
                if receiver:bound["self"]=receiver
                if len(body.statements)==1 and not method:
                    return value(body.statements[-1].value,bound)
                saved=self.types,self.locals,self.mutable,self.scopes,self.receiver
                self.types=self.types.copy() if receiver else {}
                self.types.update(body.signature.parameters)
                self.locals=bound
                self.mutable=set()
                self.scopes=[]
                self.receiver=receiver
                try:
                    for step in (body.statements if method else body.statements[:-1]):
                        self.emit_typed(step,bodies)
                    if not method:
                        return value(body.statements[-1].value)
                    return None
                finally:
                    self.types,self.locals,self.mutable,self.scopes,self.receiver=saved
            if isinstance(node,ast.UnaryOp) and expr.children:
                v=value(expr.children[0],args)
                return self.fitted(kind,v.lo,v.hi,self.bind(f"1 - {v.neg}"))
            x=-node.operand.value if isinstance(node,ast.UnaryOp) else node.value
            if self.signed_word and kind == "i64":
                return Value(kind, str(SIGN + x))
            return Value(kind,str(abs(x)&M),str(abs(x)>>64),str(int(x<0)))

        def key_text(item):
            if isinstance(item.node, ast.Subscript):
                path = ast.unparse(item.node.value)
                return f"{path}[{value(item.children[0]).lo}]"
            return ast.unparse(item.node)

        op,key,expr=stmt.op,stmt.target,stmt.value
        if self.receiver and key.startswith("self."):
            key = self.receiver + key[4:]
        def enter(tag):
            self.scopes.append((tag,self.types.copy(),self.locals.copy(),self.mutable.copy(),self.views.copy()))
        if op == "lookup":
            enter(op)
            probe = expr.node.slice
            if stmt.index is not None:
                source = probe.args[0].id
                operand = "offset " + self.bind(value(stmt.index).lo)
            else:
                source = probe.value.id
                operand = "field " + probe.attr
            layout = " ".join(n + ":" + t for n, t in self.records.get(expr.kind, {}).items())
            self.declare(f"account {key} owned {layout}")
            physical = " ".join(self.out.pop().split()[3:])
            self.out.append(f"__rbi_lookup {key} {expr.node.value.id} {source} {operand} "
                            f"{stmt.limit} {stmt.error} {physical}".strip())
        elif op == "endlookup":
            _,self.types,self.locals,self.mutable,self.views = self.scopes.pop()
            self.out.append("__rbi_endlookup")
        elif op == "while":
            # The last trip is predicate-only. Re-evaluate the full typed
            # expression inside the loop, including any checked arithmetic.
            enter(op)
            self.serial += 1
            counter = MARK + "guard" + str(self.serial)
            self.out.append(f"while {counter} in 0..{stmt.limit + 1}")
            left, right = (value(child) for child in expr.children)
            inverse = {ast.Eq: "!=", ast.NotEq: "==", ast.Lt: ">=", ast.LtE: ">",
                       ast.Gt: "<=", ast.GtE: "<"}[type(expr.node.ops[0])]
            if left.kind.startswith("u") and width(left.kind) <= 64:
                a, b = left.lo, right.lo
            else:
                a, b = self.order(left, right), "1"
            self.out.extend([f"if {a} {inverse} {b}", "break", "end",
                             f"require {counter} < {stmt.limit}"])
        elif op == "terminal_log":
            payload = expr.node.args[0].value.encode().hex() if expr.node.args else ""
            if len(expr.node.args) == 3:
                suffix = expr.node.args[2].value.encode().hex()
                self.out.append(f'__rbi_text("{payload}", {expr.node.args[1].id}, "{suffix}")')
            else:
                self.out.append(f'__rbi_text("{payload}")')
        elif op == "log64":
            # After CPI only pre-captured, infallible words can be observed.
            # Keep consecutive payments adjacent. Never hoist field reads,
            # arithmetic, validation or calls across a CPI.
            pos = len(self.out)
            while pos and self.out[pos-1].startswith("invoke("):
                pos -= 1
            # Snapshot immutable words before the source layout disappears.
            closing = (pos and self.out[pos-1].startswith("close(")
                       and len(ast.parse(self.out[pos-1], mode="eval").body.args) == 3)
            creating = (pos and self.out[pos-1].startswith("create_pda(")
                        and len(ast.parse(self.out[pos-1], mode="eval").body.args) == 6)
            if closing or creating:
                pos -= 1
            calls = self.out[pos:]
            if calls:
                check(all(isinstance(x.node, (ast.Name, ast.Constant)) for x in expr.children),
                      "log64 after close needs scalar names or literals" if closing else
                      "log64 after invoke needs scalar names or literals")
                del self.out[pos:]
            words = []
            for child in expr.children:
                word = value(child).lo
                words.append(word if word.isdecimal() else self.bind(word))
            self.out.extend(calls)
            self.out.append("__rbi_log64(" + ", ".join(words) + ")")
        elif op == "zero_tail":
            self.out.append(f"__rbi_zero_tail {key}")
        elif op == "close_owned":
            src, dst, signer, field = expr.node.args
            self.out.append(f"__rbi_close_owned {src.id} {dst.id} {signer.id} {field.attr}")
        elif op in ("store64", "store8"):
            off,rhs=(value(x).lo for x in expr.children)
            self.out.append(f"__rbi_{op}({key}, {off}) = {rhs}")
        elif op in ("push","truncate"):
            self.resize(op,key,lambda kind:value(expr),lambda:self.bind(self.fitted("u64",*value(expr)[1:]).lo))
        elif op == "move_lamports" and isinstance(expr.node.args[2], ast.Name) and expr.node.args[2].id in self.locals:
            src, dst, amount = expr.node.args
            check(amount.id not in self.mutable and self.locals[amount.id].kind == "u64",
                  "expected immutable u64")
            self.out.append(f"move_lamports({src.id}, {dst.id}, {self.locals[amount.id].lo})")
        elif op in ("create_pda", "close", "close_pda", "move_lamports"):
            self.out.append(ast.unparse(expr.node))
        elif op=="invoke":
            import copy
            from .effects import render_invocation
            tree=copy.deepcopy(expr.node)
            for arg in tree.args[2].elts:
                # The checked digest contains the same exact-width fields as
                # a direct payload. Keep the callee, roles and field tags intact.
                fields = arg.args[0].elts if ast.unparse(arg.func) == "keccak256" else (arg,)
                for field in fields:
                    for i, word in enumerate(field.args):
                        local = self.locals.get(ast.unparse(word))
                        if local is not None:
                            field.args[i] = ast.Name(local.lo, ast.Load())
            self.out.append(render_invocation(tree))
        elif expr and expr.kind=="keytest":
            if op=="if":enter(op)
            suffix=" else "+stmt.error if stmt.error else ""
            left, right = map(key_text, expr.children)
            self.out.append(f"{op} {left} {CMP[type(expr.node.ops[0])]} {right}"+suffix)
        elif expr and expr.kind in {"u256","i256"}:
            t=expr.kind
            if op in ("let","var"):
                src=self.evaluate_wide(expr.node,t)
                self.types[key]=t
                if op=="var":self.mutable.add(key)
                for (p,_),(v,_) in zip(self.field(key,t),self.field(src,t)):
                    self.out.append(f"{op} {p} = {v}")
            elif op=="store":
                if isinstance(expr.node,ast.BinOp):return self.arithmetic(key,t,expr.node)
                src=self.evaluate_wide(expr.node,t)
                for (p,_),(v,_) in zip(self.field(key,t),self.field(src,t)):
                    self.out.append(f"{p} = {v}")
            else:raise ValueError("unsupported wide statement")
        elif op=="store" and isinstance(expr.node,ast.Call) and len(expr.children)==1 and expr.children[0].kind in {"u256","i256"}:
            operand=expr.children[0]
            src=self.evaluate_wide(operand.node,operand.kind)
            return self.cast_field(key,expr.kind,ast.Call(expr.node.func,[ast.Name(src,ast.Load())],[]))
        elif op in ("if","require") and expr.children[0].kind in {"u256","i256"}:
            left,right=expr.children
            check(isinstance(right.node,ast.Constant) and right.node.value==0 and isinstance(expr.node.ops[0],(ast.Eq,ast.NotEq)),"wide comparison requires equality with zero")
            src=self.evaluate_wide(left.node,left.kind)
            words=[p for p,_ in self.field(src,left.kind)]
            if op=="if":enter(op)
            suffix=" else "+stmt.error if stmt.error else ""
            self.out.append(op+" ("+" | ".join(words)+") "+CMP[type(expr.node.ops[0])]+" 0"+suffix)
        elif op=="slice":
            from .composition import View
            parent=concrete(ast.unparse(expr.node))
            v=self.view(parent)
            lo,hi=[self.bind(self.fitted("u64",*value(x)[1:]).lo) for x in expr.children]
            self.out.extend([f"require {lo} <= {hi}",f"require {hi} <= {v.length}"])
            size=self.bind(f"{hi} - {lo}")
            start=self.bind(f"{v.offset} + {lo}")
            self.views[key]=View(v.kind,v.base,v.capacity,size,start,v.root or parent,self.bind(f"{v.offset} + {hi}"))
        elif op=="indexed" and expr.kind=="pubkey":
            index = value(stmt.index).lo
            self.out.append(f"{key}[{index}] = {key_text(expr)}")
        elif op=="indexed":
            v=self.view(key)
            index=self.bind(self.fitted("u64",*value(stmt.index)[1:]).lo)
            slots=self.address(v,index)
            self.pack([(p,None) for p in slots],value(expr))
        elif op in ("else","done","end"):
            _,self.types,self.locals,self.mutable,self.views=self.scopes.pop()
            if op=="else":enter("if")
            self.out.append(op)
        elif op=="with":
            shape, slots = self.record_arrays[ast.unparse(expr.node)]
            pos = self.snapshot(value(stmt.index))
            order = self.order(pos, Value("u64", str(stmt.limit)))
            self.out.append(f"require {order} < 1")
            records = self.records[expr.kind]
            for idx, slot in enumerate(slots):
                if shape == "split":
                    order = self.order(pos, Value("u64", str(idx)))
                    self.out.append(f"if {order} == 1")
                saved = self.types, self.locals, self.mutable, self.objects, self.paths, self.members, self.views
                self.types, self.locals, self.mutable = self.types.copy(), self.locals.copy(), self.mutable.copy()
                self.objects, self.paths, self.members, self.views = self.objects.copy(), self.paths.copy(), {}, self.views.copy()
                self.objects[key] = expr.kind
                for field, kind in records.items():
                    path = key + "." + field
                    self.types[path] = kind
                    if shape == "split":
                        self.paths[path] = self.paths[slot + "." + field]
                    elif shape == "words":
                        self.members[path] = slot, pos, tuple(records)
                    else:
                        self.members[path] = slot + "." + field, pos, ()
                self.emit_sequence(borrowed, bodies)
                self.types, self.locals, self.mutable, self.objects, self.paths, self.members, self.views = saved
                if shape == "split":
                    self.out.append("end")
        elif op=="method":
            value(expr)
        elif op=="validate_pda":self.out.append(f"{op} {key}")
        elif op in ("accept", "break"):self.out.append(op)
        elif op == "group":
            def selector(match):
                name = match[1]
                check(name in self.locals and name not in self.mutable and self.locals[name].kind=="u64",
                      "expected immutable u64 selector")
                return "select_key(" + self.locals[name].lo + ","
            for j, decl in enumerate(self.out):
                if decl.startswith("pda "):
                    self.out[j] = re.sub(r"\bselect_key\(\s*(\w+)\s*,", selector, decl)
            enter("for")
            self.types[key] = "u64"
            self.locals[key] = Value("u64", key)
            if not any(s == "let __rbi_groups = group_count()" for s in self.out):
                self.out.append("let __rbi_groups = group_count()")
            self.out.append(f"for {key} in 0..__rbi_groups limit {stmt.limit}")
        elif op=="for":
            if stmt.limit is None:
                stop=str(expr.node.value)
            else:
                length=value(expr)
                if isinstance(expr.node,ast.Call):
                    length=Value("u64",self.bind(length.lo))
                bound=self.bind(self.fitted("u64",*length[1:]).lo)
                stop=f"{bound} limit {stmt.limit}"
            enter(op)
            self.types[key]="u64"
            self.serial+=1
            index=MARK+"index"+str(self.serial)
            self.locals[key]=Value("u64",index)
            self.out.append(f"for {index} in 0..{stop}")
        elif op in ("require","if"):
            left, right = (value(child) for child in expr.children)
            # Directly branch on single-word unsigned memory predicates.
            # Both expressions have already run, including all checked casts.
            memory = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                         and n.func.id in ("load8", "load16", "load32", "load64", "load128", "is_zero", "data_len")
                         for n in ast.walk(expr.node))
            if self.signed_word and left.kind == "i64":
                a, b = left.lo, right.lo
            elif (memory or self.large_body) and left.kind.startswith("u") and width(left.kind) <= 64:
                a, b = left.lo, right.lo
            elif (memory or self.large_body) and left.kind == "u128" and isinstance(expr.node.ops[0], (ast.Eq, ast.NotEq)):
                a = f"(({left.lo} ^ {right.lo}) | ({left.hi} ^ {right.hi}))"
                b = "0"
            else:
                a, b = self.order(left, right), "1"
            if op=="if":enter(op)
            suffix=" else "+stmt.error if stmt.error else ""
            self.out.append(f"{op} {a} {CMP[type(expr.node.ops[0])]} {b}"+suffix)
        elif op=="store" and expr.kind=="pubkey":
            self.out.append(f"{key} = {key_text(expr)}")
        elif op=="store" and key in self.members:
            slots = self.member_slots(key)
            self.pack([(p, None) for p in slots], value(expr))
        elif op=="store":self.write(key,value(expr))
        elif op=="let" and expr.kind in self.records:
            record=value(expr)
            self.types[key]=expr.kind
            for field, item in record.items():
                self.locals[key + "." + field] = self.snapshot(item)
        else:
            v=value(expr)
            mutable=op=="var"
            if mutable:self.mutable.add(key)
            self.types[key]=v.kind
            separate_sign = v.kind.startswith("i") and not (self.signed_word and v.kind == "i64")
            self.locals[key]=Value(v.kind,self.bind(v.lo,mutable),
                self.bind(v.hi,mutable) if width(v.kind)==128 else "0",
                self.bind(v.neg,mutable) if separate_sign else "0")

    def statement(self, line):
        def parse(s):
            n = ast.parse(s, mode="eval").body
            check(sum(1 for _ in ast.walk(n)) <= 256, "integer expression too large")
            return n

        def enter(tag):
            self.scopes.append((tag, self.types.copy(), self.locals.copy(), self.mutable.copy()))

        if line in ("else", "end", "done"):
            check(self.scopes, "unexpected block end")
            tag, self.types, self.locals, self.mutable = self.scopes.pop()
            check(tag == ("for" if line == "done" else "if"), "incorrect integer scope")
            if line == "else":
                enter("if")
            self.out.append(line)
            return
        loop = re.fullmatch(r"for (\w+) in 0\.\.(\w+(?:\.\w+)?)(?: limit (\d+))?", line)
        if loop:
            key, stop, cap = loop.groups()
            check(ident(key) not in self.types, "duplicate index")
            if stop.isdecimal():
                check(cap is None, "literal loop already bounded")
            else:
                check(
                    cap and self.types.get(stop, "i")[0] == "u",
                    "runtime loop needs unsigned bound and limit",
                )
                stop = self.bind(self.fitted("u64", *self.read(stop)[1:]).lo)
            enter("for")
            self.types[key] = "u64"
            self.locals[key] = Value("u64", key)
            self.out.append(f"for {key} in 0..{stop}" + (f" limit {cap}" if cap else ""))
            return
        if line.startswith(("require ", "if ")):
            cmd, rest = line.split(None, 1)
            cond, sep, error = rest.partition(" else ")
            check(
                not sep or (cmd == "require" and error.isdecimal() and int(error) >= 16),
                "invalid error code",
            )
            n = parse(cond)
            check(
                isinstance(n, ast.Compare) and len(n.ops) == 1 and type(n.ops[0]) in CMP,
                "expected integer comparison",
            )
            right = n.comparators[0]
            t = self.infer(n.left) or self.infer(right) or "u64"
            result = self.order(self.expr(n.left, t), self.expr(right, t))
            if cmd == "if":
                enter("if")
            self.out.append(f"{cmd} {result} {CMP[type(n.ops[0])]} 1" + sep + error)
            return
        if line == "accept":
            check(not self.scopes, "unclosed block")
            self.out.append(line)
            return
        local = re.fullmatch(r"(var|let)\s+(\w+)(?:\s*:\s*(\w+))?\s*=\s*(.+)", line)
        if local:
            mode, key, t, expr = local.groups()
            check(ident(key) not in self.types and key not in TYPES, "duplicate or reserved local")
            v = self.expr(parse(expr), t)
            mutable = mode == "var"
            if mutable:
                self.mutable.add(key)
            self.types[key] = v.kind
            self.locals[key] = Value(
                v.kind,
                self.bind(v.lo, mutable),
                self.bind(v.hi, mutable) if width(v.kind) == 128 else "0",
                self.bind(v.neg, mutable) if v.kind[0] == "i" else "0",
            )
            return
        key, sep, expr = line.partition("=")
        key = key.strip()
        check(sep and key in self.types, "unsupported checked integer statement")
        self.write(key, self.expr(parse(expr.strip()), self.types[key]))


def lower_analyzed(analysis, models=None, *, compact_predicates=False, signed_word=False,
                   skip_quotient_zeros=False, word_quotients=False, fused_borrow=False):
    """Physical scalar lowering. No source parser or function type inference."""
    from .typed_calls import CheckedProgram
    check(analysis.entry is not None and not analysis.fallback, "incomplete semantic model")
    from .composition import Composed
    from .quad import QuadLower
    class Layout(Composed,QuadLower):
        pass
    c=Layout()
    c.records={n:dict(fields) for n,fields in analysis.records}
    c.typed_calls=[]
    c.receiver=None
    c.members={}
    c.backing=0
    c.record_arrays={}
    check(type(signed_word) is bool, "expected explicit signed word policy")
    c.signed_word = signed_word and _word_entry(analysis)
    check(type(skip_quotient_zeros) is bool, "expected explicit quotient zero policy")
    c.skip_quotient_zeros = skip_quotient_zeros
    _check_quotient_policy(skip_quotient_zeros, word_quotients, fused_borrow)
    c.word_quotients = word_quotients
    c.fused_borrow = fused_borrow
    # Structured code with more statements than a frame has word slots
    # benefits from avoiding materialized three-way comparisons.
    c.large_body = compact_predicates or len(analysis.entry.statements) > 4096 // 8
    c.budget=4096
    c.native=analysis.native
    c.out.append(" ".join(analysis.declarations[0].prefix))
    for body in analysis.functions:
        if body.signature.owner is None and body.signature.name in c.native:
            if body.signature.result in ("u128", "i128"):
                from .wide_calls import declaration
                c.out.append(declaration(body))
                continue
            import copy
            tree=copy.deepcopy(body.statements[0].value.node)
            for n in ast.walk(tree):
                if isinstance(n,ast.Call):n.func.id="__rbi_leaf_"+n.func.id
            params=", ".join(k for k,_ in body.signature.parameters)
            c.out.append(f"fn __rbi_leaf_{body.signature.name}({params}) = {ast.unparse(tree)}")
    for decl in analysis.declarations[1:]:
        if decl.prefix[0] in ("callee","pda"):c.out.append(" ".join(decl.prefix))
        else:c.record_layout(decl)
    marker = len(c.out)
    c.out.append("let __rbi_marker = 0")
    for v in c.views.values():
        if not v.length.isdecimal():c.out.append(f"require {v.length} <= {v.capacity}")
    bodies={(b.signature.owner,b.signature.name):b for b in analysis.functions}
    # Include every implicit check from views, casts and arithmetic. Checks
    # generated by the *next* statement must stay after writable validation.
    statements = analysis.entry.statements
    end = next((i for i, s in enumerate(statements) if s.op != "require"), len(statements))
    c.emit_sequence(statements[:end], bodies)
    prefix = tuple(c.out[marker:]) if end and models is not None else ()
    c.emit_sequence(statements[end:], bodies)
    if models is not None:
        models.append(CheckedProgram(tuple(b.signature for b in analysis.functions),tuple(c.typed_calls),
                                     False,analysis,prefix))
    return "\n".join(c.out),c.layouts


def _check_quotient_policy(prefix, blocks, fused):
    check(type(blocks) is bool and not (blocks and prefix),
          "expected one explicit word quotient policy")
    check(type(fused) is bool and (not fused or blocks),
          "fused borrow requires word quotients")


def lower(source, *, models=None, compact_predicates=False, signed_word=False, byte_stores=False,
          skip_quotient_zeros=False, word_quotients=False, fused_borrow=False):
    # The explicit mode gives old u8/u64/u128 programs byte stability.
    check(type(signed_word) is bool, "expected explicit signed word policy")
    check(type(skip_quotient_zeros) is bool, "expected explicit quotient zero policy")
    _check_quotient_policy(skip_quotient_zeros, word_quotients, fused_borrow)
    code = re.sub(r"#.*", "", source)
    if not re.search(r"(?m)^\s*checked integers\s*$", code):
        check("__rbi_marker" not in code.split(), "reserved integer marker")
        return source, None
    check(
        len(source) <= MAX_SOURCE and MARK not in code and "__rb17" not in code,
        "invalid checked integer source",
    )
    from .semantics import analyze
    analysis = analyze(source, strict=False, byte_stores=byte_stores)
    if analysis.entry:
        return lower_analyzed(analysis, models, compact_predicates=compact_predicates,
                              signed_word=signed_word, skip_quotient_zeros=skip_quotient_zeros,
                              word_quotients=word_quotients, fused_borrow=fused_borrow)
    leaves = {}
    original_source = source
    if re.search(r"(?m)^\s*(?:native fn |endfn\b|with mut )", code):
        from .blocks import expand

        source, leaves = expand(code)
    if (
        leaves
        or re.search(
            r"(?m)^\s*(?:pda |callee |move_lamports\(|close_pda\()| (?:clockvar|rentvar|token2022|mint2022|allow_frozen|token_any|mint_any|remaining)\b", code
        )
        or re.search(r"(?m)^\s*(?:struct |fn )|\[", code)
    ):
        from .composition import Composed

        if re.search(r":\s*[iu]256\b",code):
            from .quad import QuadLower
            class WideComposed(Composed,QuadLower):
                pass
            c=WideComposed()
        else:c = Composed()
        c.leaves = leaves
    elif re.search(r":\s*[iu]256\b",code):
        from .quad import QuadLower
        c = QuadLower()
    else:
        c = Lower()
    c.skip_quotient_zeros = skip_quotient_zeros
    c.word_quotients = word_quotients
    c.fused_borrow = fused_borrow
    started = False
    c.typed_calls = []
    for i, raw in enumerate(source.splitlines(), 1):
        c.current_line = i
        line = raw.partition("#")[0].strip()
        if not line or line == "checked integers":
            continue
        try:
            if line.startswith("program "):
                c.out.append(line)
                for name, (args, expression) in leaves.items():
                    c.out.append(f"fn __rbi_leaf_{name}({', '.join(args)}) = {expression}")
            elif line.startswith(("struct ", "fn ")):
                check(not started, "late definition")
                c.define(line)
            elif line.startswith(("callee ", "pda ")):
                check(not started, "late declaration")
                if line.startswith("callee "):
                    c.keys.add(line.split()[1] + ".key")
                c.out.append(line)
            elif line.startswith(("input ", "account ")):
                check(not started, "late declaration")
                c.declare(line)
            else:
                if not started:
                    c.out.append("let __rbi_marker = 0")
                    started = True
                c.statement(line)
            check(len(c.out) <= 16384, "integer lowering too large")
        except (ValueError, SyntaxError, RecursionError) as e:
            raise ValueError(f"integer source line {i}: {e}") from e
    check(started and not c.scopes, "missing integer body or unclosed block")
    if models is not None:
        from .typed_calls import CheckedProgram
        models.append(CheckedProgram(
            tuple(d.signature for d in getattr(c, "funcs", {}).values()),
            tuple(c.typed_calls), original_source != source, analysis))
    return "\n".join(c.out), c.layouts
