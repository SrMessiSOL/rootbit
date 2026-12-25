"""Resolve the straight-line action subset once, before ABI or code generation."""
import ast
from dataclasses import dataclass
import re

from .integers import TYPES


@dataclass(frozen=True)
class Field:
    owner: str
    name: str
    kind: str


@dataclass(frozen=True)
class Expr:
    kind: str
    op: str
    args: tuple


@dataclass(frozen=True)
class Store:
    dst: Field
    value: Expr


@dataclass(frozen=True)
class Require:
    lhs: Expr
    relation: str
    rhs: Expr
    error: int


@dataclass(frozen=True)
class Permission:
    name: str
    access: str
    signer: bool


@dataclass(frozen=True)
class Operation:
    name: str
    tag: int
    roles: tuple[Permission, ...]
    inputs: tuple[Field, ...]
    fields: tuple[Field, ...]
    body: tuple[Store | Require, ...]


def resolve(action):
    env, writable, fields, inputs = {}, set(), [], []

    def define(key, field):
        if key in env or field.kind not in (*TYPES, "pubkey"):
            raise ValueError(f"invalid field {key}")
        env[key] = field

    for role in action.roles:
        define(role.name + ".key", Field(role.name, "key", "pubkey"))
        members = (tuple(part.split(":") for part in role.layout.split())
                   if isinstance(role.layout, str) else role.layout.fields)
        for name, kind in members:
            if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
                raise ValueError("invalid field name")
            field = Field(role.name, name, kind)
            define(role.name + "." + name, field)
            fields.append(field)
            if role.access == "write":
                writable.add(field)
    for param in action.params:
        f = Field("", param.name, param.kind)
        define(param.name, f)
        inputs.append(f)

    def ref(node):
        key = ast.unparse(node)
        if not isinstance(node, (ast.Name, ast.Attribute)) or key not in env:
            raise ValueError(f"unknown reference {key}")
        return env[key]

    def expr(node, hint=None):
        if isinstance(node, (ast.Name, ast.Attribute)):
            f = ref(node)
            return Expr(f.kind, "load", (f,))
        if isinstance(node, ast.Constant) and type(node.value) is int and hint in TYPES:
            return Expr(hint, "const", (TYPES[hint].check(node.value),))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            if isinstance(node.operand, ast.Constant) and type(node.operand.value) is int and hint in TYPES:
                return Expr(hint, "const", (TYPES[hint].check(-node.operand.value),))
            x = expr(node.operand, hint)
            if x.kind in TYPES:
                return Expr(x.kind, "neg", (x,))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and
                node.func.id in TYPES and len(node.args) == 1 and not node.keywords):
            x = expr(node.args[0], node.func.id)
            if x.kind in TYPES:
                return Expr(node.func.id, "cast", (x,))
        if isinstance(node, ast.BinOp):
            op = {ast.Add: "add", ast.Sub: "sub", ast.Mult: "mul",
                  ast.Div: "div", ast.Mod: "rem"}.get(type(node.op))
            a = expr(node.left, hint)
            b = expr(node.right, a.kind)
            if op and a.kind == b.kind and a.kind in TYPES:
                return Expr(a.kind, op, (a, b))
        raise ValueError("expected checked expression with matching operand types")

    # Functions are closed scalar expressions. Type-check even unused ones.
    functions = {}
    outer = env
    for fn in action.functions:
        env = {p.name: Field("$arg", p.name, p.kind) for p in fn.params}
        result = expr(ast.parse(fn.expression, mode="eval").body, fn.result)
        if result.kind != fn.result:
            raise ValueError("function return type mismatch")
        functions[fn.name] = (tuple(env.values()), result)
    env = outer
    body = []

    def bind(name, kind, value):
        if kind not in TYPES or value.kind != kind:
            raise ValueError("local type mismatch")
        dst = Field("$local", name, kind)
        body.append(Store(dst, value))
        return dst

    def rhs_value(node, kind):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in functions):
            return expr(node, kind)
        params, result = functions[node.func.id]
        if node.keywords or len(params) != len(node.args):
            raise ValueError("function arity mismatch")
        # Evaluate arguments exactly once, left-to-right, including unused ones.
        slots = {}
        for p, arg in zip(params, node.args):
            slots[p] = bind(f"$arg{len(body)}", p.kind, expr(arg, p.kind))

        def instantiate(x):
            if x.op == "load":
                return Expr(x.kind, "load", (slots[x.args[0]],))
            if x.op == "const":
                return x
            return Expr(x.kind, x.op, tuple(instantiate(a) for a in x.args))

        return instantiate(result)

    for line in action.body.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("let "):
            match = re.fullmatch(r"let ([a-z][a-z0-9_]*)\s*:\s*([iu][0-9]+)\s*=\s*(.+)", line)
            if not match:
                raise ValueError("expected let name: type = expression")
            name, kind, source = match.groups()
            if name in functions or any(r.name == name for r in action.roles):
                raise ValueError("local name conflicts with declaration")
            value = rhs_value(ast.parse(source, mode="eval").body, kind)
            define(name, bind(name, kind, value))
        elif line.startswith("require "):
            condition, sep, code = line[8:].rpartition(" else ")
            if not sep or not code.isdecimal() or not 16 <= int(code) <= 2147483647:
                raise ValueError("expected custom error")
            node = ast.parse(condition, mode="eval").body
            if not isinstance(node, ast.Compare) or len(node.ops) != 1:
                raise ValueError("expected one comparison")
            a = expr(node.left)
            b = expr(node.comparators[0], a.kind)
            op = {ast.Eq:"==", ast.NotEq:"!=", ast.Gt:">", ast.Lt:"<",
                  ast.GtE:">=", ast.LtE:"<="}.get(type(node.ops[0]))
            if not op or a.kind != b.kind or (a.kind == "pubkey" and op not in ("==", "!=")):
                raise ValueError("invalid comparison")
            body.append(Require(a, op, b, int(code)))
        else:
            lhs, sep, rhs = line.partition("=")
            if not sep:
                raise ValueError("expected assignment")
            dst = ref(ast.parse(lhs.strip(), mode="eval").body)
            if dst not in writable:
                raise ValueError("expected writable field")
            value = rhs_value(ast.parse(rhs.strip(), mode="eval").body, dst.kind)
            if value.kind != dst.kind:
                raise ValueError("explicit checked cast required")
            body.append(Store(dst, value))
    if not body:
        raise ValueError("empty body")
    roles = tuple(Permission(r.name, r.access.value, r.signer) for r in action.roles)
    return Operation(action.name, action.tag, roles, tuple(inputs),
                     tuple(fields), tuple(body))
