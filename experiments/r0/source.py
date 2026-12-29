"""Small independent reader for trusted scalar .root examples. No compiler imports."""
import ast
import re
from r0 import require, Reject

MAX = 2**64 - 1
ID = r"[A-Za-z_][A-Za-z_0-9]*"


def guard(ok, status, site):
    if not ok:
        raise Reject(site, status)


def expr(text):
    tree = ast.parse(text, mode="eval").body
    allowed = (ast.Name, ast.Constant, ast.Load, ast.Attribute, ast.Subscript,
               ast.Call, ast.Compare, ast.BinOp, ast.Add, ast.Sub, ast.Mult,
               ast.Gt, ast.Lt, ast.GtE, ast.LtE, ast.Eq, ast.NotEq)
    for node in ast.walk(tree):
        require(isinstance(node, allowed), "unsupported expression")
        if isinstance(node, ast.Constant):
            require(type(node.value) is int and 0 <= node.value <= MAX, "literal")
        if isinstance(node, ast.Compare):
            require(len(node.ops) == 1, "chained comparison")
        if isinstance(node, ast.Call):
            require(isinstance(node.func, ast.Name) and not node.keywords, "call")
    return tree


def statement(line, errors):
    if line.startswith("require "):
        cond, sep, name = line[8:].partition(" else ")
        return ("require", errors[name] if sep else 13, expr(cond))
    if line.startswith("return "):
        return ("return", None, expr(line[7:]))
    lhs, sep, rhs = line.partition(" = ")
    require(sep, "expected assignment")
    if lhs.startswith("let "):
        m = re.fullmatch(f"let ({ID})(?::(u8|u64))?", lhs)
        require(m, "unsupported let")
        return ("let", m.groups(), expr(rhs))
    return ("store", expr(lhs), expr(rhs))


class Program:
    def __init__(self, source):
        lines = iter(x.strip() for x in source.splitlines() if x.strip())
        require(re.fullmatch(f"program {ID}", next(lines, "")), "header")
        self.types = {"u8": (1, 256), "u64": (8, MAX+1)}
        self.functions, errors, self.body = {}, {}, []
        self.args = self.fields = None
        for line in lines:
            words = line.split()
            if words[0] == "error":
                _, name, eq, code = words
                require(eq == "=" and name not in errors and 0 < int(code) < 2**32, "error")
                errors[name] = int(code)
            elif words[:2] == ["checked", "enum"]:
                name, variants = words[2], words[3:]
                require(name not in self.types and 1 <= len(set(variants)) == len(variants) <= 256, "enum")
                self.types[name] = (1, len(variants))
            elif words[0] == "input":
                require(self.args is None, "duplicate input")
                self.args, self.input_size = self.layout(words[1:], False)
            elif words[0] == "account":
                require(self.fields is None, "one account required")
                self.account = words[1]
                self.signer = words[2] == "signer"
                rest = words[3:] if self.signer else words[2:]
                require(rest[:2] == ["mut", "owned"], "account mode")
                self.fields, self.size = self.layout(rest[2:], True)
            elif words[0] == "fn":
                m = re.fullmatch(fr"fn ({ID})\(({ID})\)", line)
                require(m, "expected unary function")
                name, param = m.groups()
                body = []
                for item in lines:
                    if item == "end":
                        break
                    body.append(statement(item, errors))
                else:
                    raise ValueError("unclosed function")
                require(name not in self.functions and body and body[-1][0] == "return"
                        and all(s[0] in ("let", "require") for s in body[:-1]), "function")
                self.functions[name] = (param, body)
            elif line == "accept":
                require(next(lines, None) is None, "trailing source")
                break
            else:
                op = statement(line, errors)
                require(op[0] != "return", "top-level return")
                self.body.append(op)
        else:
            raise ValueError("missing accept")
        require(self.fields and self.args, "missing declarations")

    def layout(self, words, arrays):
        fields, offset = {}, 0
        for word in words:
            m = re.fullmatch(fr"({ID}):({ID})(?:\[([0-9]+)\])?", word)
            require(m, "field")
            name, ty, length = m.groups()
            require(name not in fields and ty in self.types, "field type/name")
            count = int(length) if length else 1
            require(1 <= count <= 64 and (arrays or not length), "array")
            width, limit = self.types[ty]
            fields[name] = (offset, width, limit, count if length else None)
            offset += width * count
        return fields, offset

    def step(self, ix, data, state, owner, writes, index):
        guard(ix["roles"] == ["S"], 1, "roles")
        guard(not self.signer or "S" in ix["signer"], 3, "signature")
        guard("S" in ix["writable"], 4, "writable")
        guard(len(state) == self.size, 6, "state length")
        guard(len(data) == self.input_size, 8, "input length")
        guard(owner == "P", 9, "owner")
        def read(buf, pos, width):
            return int.from_bytes(buf[pos:pos+width], "little")
        env = {}
        for layout, buf in [(self.args, data), (self.fields, state)]:
            for name, (base, width, limit, length) in layout.items():
                for i in range(length or 1):
                    value = read(buf, base+i*width, width)
                    guard(value < limit, 13, "discriminant")
                    if layout is self.args:
                        env[name] = value

        def location(node, scope):
            sub = isinstance(node, ast.Subscript)
            field = node.value if sub else node
            require(isinstance(field, ast.Attribute) and isinstance(field.value, ast.Name)
                    and field.value.id == self.account, "field reference")
            base, width, limit, length = self.fields[field.attr]
            require(sub == (length is not None), "index required for array only")
            name = field.attr
            if sub:
                pos = value_of(node.slice, scope)
                guard(0 <= pos < length, 13, "bounds")
                base += width*pos
                name += f"[{pos}]"
            return name, base, width, limit

        def value_of(node, scope):
            if isinstance(node, ast.Constant):
                return node.value
            if isinstance(node, ast.Name):
                return scope[node.id]
            if isinstance(node, (ast.Attribute, ast.Subscript)):
                _, pos, width, _ = location(node, scope)
                return read(state, pos, width)
            if isinstance(node, ast.BinOp):
                a, b = value_of(node.left, scope), value_of(node.right, scope)
                v = {ast.Add: a+b, ast.Sub: a-b, ast.Mult: a*b}[type(node.op)]
                guard(0 <= v <= MAX, 11, "arithmetic")
                return v
            if isinstance(node, ast.Compare):
                a, b = value_of(node.left, scope), value_of(node.comparators[0], scope)
                return {ast.Gt:a>b, ast.Lt:a<b, ast.GtE:a>=b, ast.LtE:a<=b,
                        ast.Eq:a==b, ast.NotEq:a!=b}[type(node.ops[0])]
            if isinstance(node, ast.Call):
                require(len(node.args) == 1, "arity")
                param, block = self.functions[node.func.id]
                return execute(block, {param:value_of(node.args[0], scope)})
            raise ValueError("unsupported expression")

        def execute(body, scope):
            for op, target, rhs in body:
                value = value_of(rhs, scope)
                if op == "require":
                    guard(value, target, "guard")
                elif op == "return":
                    return value
                elif op == "let":
                    name, ty = target
                    require(name not in scope, "duplicate local")
                    if ty:
                        guard(value < self.types[ty][1], 13, "let width")
                    scope[name] = value
                else:
                    field, pos, width, limit = location(target, scope)
                    guard(value < limit, 13, "store width")
                    old = read(state, pos, width)
                    state[pos:pos+width] = value.to_bytes(width, "little")
                    writes.append([index, field, str(old), str(value)])
        execute(self.body, env)
