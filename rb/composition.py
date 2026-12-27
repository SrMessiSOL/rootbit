"""Typed scalar composition. Views are logical elements, physical spans use v4 indexing."""

import ast
import re
from typing import NamedTuple
from .numeric import Lower, Value, TYPES, MARK, ident, check, width


class View(NamedTuple):
    kind: str
    base: str
    capacity: int
    length: str
    offset: str = "0"
    root: str = ""
    end: str = ""
    pitch: int = 0
    byte: int = 0


class Composed(Lower):
    def __init__(self):
        super().__init__()
        self.records = {}
        self.objects = {}
        self.funcs = {}
        self.native_fields = set()
        self.views = {}
        self.saved = []
        self.paths = {}
        self.lengths = set()
        self.calls = []
        self.env = None
        self.budget = 4096
        self.keys = set()
        self.group=None

    def define(self, line):
        if line.startswith("struct "):
            _, name, *parts = line.split()
            check(ident(name) not in TYPES and name not in self.records and parts, "invalid record")
            fields = {}
            for p in parts:
                k, _, t = p.partition(":")
                check(
                    ident(k) not in fields
                    and (
                        t in self.field_types
                        or t in self.records
                        or (
                            t.partition("[")[0] in self.field_types
                            and re.fullmatch(r"\w+\[(?:\w+<=)?\d+\]", t)
                        )
                    ),
                    "invalid record field",
                )
                fields[k] = t
            self.records[name] = fields
            return
        m = re.fullmatch(r"fn (?:(\w+)\.)?(\w+)\(([^()]*)\)\s*->\s*(\w+)\s*=\s*(.+)", line)
        check(m, "expected typed expression function")
        owner, name, args, out, expr = m.groups()
        check(
            (not owner or owner in self.records)
            and ident(name) not in TYPES | {"len"}
            and (owner, name) not in self.funcs
            and out in self.field_types,
            "invalid function",
        )
        params = [a.strip() for a in args.split(",")] if args.strip() else []
        if owner:
            check(params and params.pop(0) == "self", "method needs self")
        sig = {}
        for p in params:
            k, _, t = p.partition(":")
            check(
                ident(k.strip()) not in sig and k.strip() != "self" and t.strip() in self.field_types,
                "invalid parameter",
            )
            sig[k.strip()] = t.strip()
        tree = ast.parse(expr, mode="eval").body
        check(sum(1 for _ in ast.walk(tree)) <= 256, "function too large")
        from .typed_calls import Definition, Signature
        signature = Signature(owner, name, tuple(sig.items()), out, self.current_line)
        self.funcs[owner, name] = Definition(signature, tree)

    def declare(self, line):
        words = line.split()
        acc = words[0] == "account"
        prefix = words[1] + "." if acc else ""
        parts = words[: 2 if acc else 1]
        if acc and words[2:4]==["remaining","group"]:
            check(len(words)>=7 and words[4].isdigit(),"invalid group")
            self.group=(words[1],int(words[4]))
            if words[6] == "owned":
                self.declare(" ".join(("account", words[5], "owned", *words[7:])))
                line = " ".join((*words[:7], *self.out.pop().split()[3:]))
            self.out.append(line)
            return
        if acc:
            self.types.update({prefix+"is_signer":"u8",prefix+"is_writable":"u8"})
            self.keys.update({prefix + "key", prefix + "owner"})
            self.types.update({prefix + "lamports": "u64", prefix + "size": "u64"})
            if "mint2022" in words or "mint_any" in words:
                self.types[prefix+"supply"]="u64"
                self.types[prefix+"decimals"]="u8"
            if "token" in words or "token2022" in words or "token_any" in words:
                self.types[prefix+"delegated_amount"]="u64"
                self.keys.add(prefix+"delegate")
                self.keys.update({prefix + "authority", prefix + "mint"})
                self.native_fields.update(
                    [prefix + "delegate_option", prefix + "close_authority_option"]
                )
                self.types[prefix + "balance"] = "u64"
                self.types[prefix + "delegate_option"] = "u32"
                self.types[prefix + "close_authority_option"] = "u32"
            if "clockvar" in words:
                self.types[prefix + "unix_timestamp"] = "i64"
            if "rentvar" in words:
                self.types[prefix + "per_byte"] = "u64"

        def add(key, t, depth=0):
            self.budget -= 1
            check(depth <= 12 and self.budget >= 0, "layout too large")
            path = prefix + key
            check(
                path not in self.objects and path not in self.types and path not in self.views,
                "duplicate field",
            )
            if t in self.records:
                self.objects[path] = t
                for k, sub in self.records[t].items():
                    add(key + "." + k, sub, depth + 1)
                return
            physical = key.replace(".", MARK)
            self.paths[path] = prefix + physical
            if re.fullmatch(r"opaque[1-9][0-9]*",t):
                check(acc,"opaque requires account")
                parts.append(physical+":"+t)
                return
            if t == "pubkey":
                self.keys.add(path)
                parts.append(physical + ":pubkey")
                return
            if t in self.field_types:
                self.types[path] = t
                fields = super(Composed, self).field(physical, t)
                self.layouts[path] = dict(type=t, fields=[prefix + k for k, _ in fields])
                parts.extend(k + ":" + kind for k, kind in fields)
                return
            m = re.fullmatch(r"(\w+)\[(?:(\w+)<=)?(\d+)\]", t)
            if m and m[1] == "pubkey":
                check(not depth and not m[2] and 1 <= int(m[3]) <= 1024,
                      "expected a fixed top-level pubkey array")
                self.layouts[path] = dict(type="pubkey", capacity=int(m[3]),
                                          base=prefix+physical, stride=32, length=None)
                parts.append(f"{physical}:{t}")
                return
            if m and m[1] in self.records and key.startswith("rbblock_"):
                fields = self.records[m[1]]
                cap = int(m[3])
                pitch = sum(width(t) // 8 for t in fields.values())
                check(0 < cap * pitch <= 1024 and not m[2], "unsupported record span")
                base = prefix + physical + MARK + "span"
                offset = 0
                for member, t in fields.items():
                    check(t in TYPES and width(t) <= 64, "expected narrow integer record")
                    self.views[path + "." + member] = View(
                        t, base, cap, str(cap), pitch=pitch, byte=offset
                    )
                    offset += width(t) // 8
                parts.append(f"{physical}{MARK}span:u8[{cap * pitch}]")
                self.layouts[path] = dict(type=m[1], capacity=cap, base=base, stride=pitch)
                return
            check(m and m[1] in self.field_types, "expected scalar array")
            kind, length, cap = m[1], m[2], int(m[3])
            stride, unit = self.units(kind)
            check(1 <= cap * stride <= 1024, "array exceeds physical span")
            base = prefix + physical + MARK + "span"
            if length:
                length = prefix + key.rpartition(".")[0] + ("." if "." in key else "") + length
                check(
                    self.types.get(length) == "u64" and length not in self.lengths,
                    "expected separate preceding u64 length",
                )
                self.lengths.add(length)
                length = self.paths[length]
                self.lengths.add(length)
            self.views[path] = View(kind, base, cap, length or str(cap))
            self.layouts[path] = dict(
                type=kind, capacity=cap, length=length, base=base, stride=stride
            )
            parts.append(f"{physical}{MARK}span:{unit}[{cap * stride}]")

        for p in words[len(parts) :]:
            if ":" not in p:
                parts.append(p)
                continue
            k, _, t = p.partition(":")
            add(ident(k), t)
        self.out.append(" ".join(parts))

    def field(self, key, t):
        return super().field(self.paths.get(key, key), t)

    def units(self, t):
        return (width(t) // 64, "u64") if width(t) >= 64 else (width(t) // 8, "u8")

    def resolve(self, key):
        if self.env is None:
            return key
        if key.startswith("self.") and self.env[0]:
            return self.env[0] + key[4:]
        check(key in self.env[1], "functions cannot capture " + key)
        return key

    def read(self, key):
        key = self.resolve(key)
        if self.env and key in self.env[1]:
            return self.env[1][key]
        if key in self.native_fields:
            return Value("u32", self.bind(key))
        return super().read(key)

    def view(self, key):
        check(self.env is None and key in self.views, "unknown array or slice")
        v = self.views[key]
        if v.root:
            self.out.append(f"require {v.end} <= {self.views[v.root].length}")
        return v

    def index(self, n):
        t = self.infer(n) or "u64"
        check(t in TYPES and t.startswith("u"), "unsigned index required")
        return self.bind(self.fitted("u64", *self.expr(n, t)[1:]).lo)

    def address(self, v, i):
        stride, _ = self.units(v.kind)
        self.out.append(f"require {i} < {v.length}")
        if v.pitch:
            pos = self.bind(f"{i} * {v.pitch} + {v.byte}")
            stride = width(v.kind) // 8
        else:
            pos = self.bind(f"({v.offset} + {i}) * {stride}")
        return [f"{v.base}[{self.bind(f'{pos} + {j}')}]" for j in range(stride)]

    def target(self, n):
        if isinstance(n.func, ast.Attribute):
            obj = self.resolve(ast.unparse(n.func.value))
            check(obj in self.objects, "expected record receiver")
            return obj, (self.objects[obj], n.func.attr)
        return None, (None, ast.unparse(n.func))

    def infer(self, n):
        if isinstance(n, ast.Subscript):
            return self.view(ast.unparse(n.value)).kind
        if isinstance(n, ast.Call):
            if ast.unparse(n.func) in self.leaves:
                return "u64"
            if ast.unparse(n.func) == "len":
                return "u64"
            _, key = self.target(n)
            if key in self.funcs:
                return self.funcs[key].signature.result
        if isinstance(n, (ast.Name, ast.Attribute)) and self.env:
            key = self.resolve(ast.unparse(n))
            return self.env[1][key].kind if key in self.env[1] else self.types.get(key)
        return super().infer(n)

    def expr(self, n, t=None):
        if isinstance(n,ast.Call) and ast.unparse(n.func)=="data_len":
            check(t in (None,"u64") and len(n.args)==1 and isinstance(n.args[0],ast.Name) and not n.keywords,"expected data_len(account)")
            return Value("u64",self.bind(ast.unparse(n)))
        if isinstance(n,ast.Call) and ast.unparse(n.func) in {"load8","load16","load32","load64","key_at","key_matches","owned_by_key"}:
            op=ast.unparse(n.func)
            check(t in (None,"u64") and len(n.args)==(3 if op in {"key_at","key_matches"} else 2) and not n.keywords,"invalid account read")
            if op=="owned_by_key":
                check(isinstance(n.args[1],ast.Constant) and isinstance(n.args[1].value,str) and n.args[1].value.isalnum(),"expected literal program key")
            if op!="owned_by_key":
                offset=self.expr(n.args[1],"u64")
                n.args[1]=ast.parse(offset.lo,mode="eval").body
            return Value("u64",self.bind(ast.unparse(n).replace("'",'"')))
        if isinstance(n, ast.Call) and ast.unparse(n.func) == "bump_of":
            check(
                t in (None, "u8")
                and len(n.args) == 1
                and not n.keywords
                and isinstance(n.args[0], ast.Name),
                "expected bump_of(account)",
            )
            return Value("u8", self.bind(ast.unparse(n)))
        if isinstance(n, ast.Call) and ast.unparse(n.func) in self.leaves:
            name = ast.unparse(n.func)
            check(
                not n.keywords and len(n.args) == len(self.leaves[name][0]) and t in (None, "u64"),
                "native call type mismatch",
            )
            args = [self.expr(a, "u64").lo for a in n.args]
            return Value("u64", self.bind(f"__rbi_leaf_{name}({', '.join(args)})"))
        if isinstance(n, ast.Subscript):
            v = self.view(ast.unparse(n.value))
            check(not t or t == v.kind, "array element type mismatch")
            return self.unpack(v.kind, [self.bind(x) for x in self.address(v, self.index(n.slice))])
        if isinstance(n, ast.Call):
            if ast.unparse(n.func) == "len":
                check(
                    not n.keywords and len(n.args) == 1 and t in (None, "u64"), "expected len(view)"
                )
                if self.group and ast.unparse(n.args[0])==self.group[0]:
                    return Value("u64",self.bind("group_count()"))
                return Value("u64", self.view(ast.unparse(n.args[0])).length)
            obj, key = self.target(n)
            if key in self.funcs:
                definition = self.funcs[key]
                call = definition.signature.resolve(n, t, obj, self.current_line)
                args = {k: self.expr(arg, a) for k, a, arg in call.arguments()}
                self.typed_calls.append(call)
                self.budget -= 1
                check(
                    self.budget >= 0 and key not in self.calls and len(self.calls) < 16,
                    "recursive or excessive expansion",
                )
                old = self.env
                self.env = obj, args
                self.calls.append(key)
                value = self.expr(definition.body, call.signature.result)
                self.calls.pop()
                self.env = old
                return value
        return super().expr(n, t)

    def resize(self,op,key,element,bound):
        v = self.view(key)
        check(
            not v.root and "." in v.base and v.length in self.lengths,
            "resize needs bounded account array",
        )
        if op == "push":
            self.out.append(f"require {v.length} < {v.capacity}")
            slots = self.address(v._replace(length=str(v.capacity)), self.bind(v.length))
            self.pack([(p, None) for p in slots], element(v.kind))
            self.out.append(f"{v.length} = {v.length} + 1")
        else:
            size = bound()
            self.out.extend([f"require {size} <= {v.length}", f"{v.length} = {size}"])

    def statement(self, line):
        if not hasattr(self, "started"):
            self.started = True
            for v in self.views.values():
                if not v.length.isdecimal():
                    self.out.append(f"require {v.length} <= {v.capacity}")
        target, eq, source = line.partition(" = ")
        if eq and target in self.keys:
            check(source in self.keys, "expected public key")
            self.out.append(f"{self.paths.get(target, target)} = {self.paths.get(source, source)}")
            return
        if line.startswith(("create_pda(", "invoke(", "close(", "move_lamports(", "close_pda(")):
            node = ast.parse(line, mode="eval").body
            check(isinstance(node, ast.Call) and not node.keywords, "expected effect call")
            if line.startswith("move_lamports("):
                check(
                    len(node.args) == 3 and self.types.get(ast.unparse(node.args[2])) == "u64",
                    "lamports require a u64 field or input",
                )
                check(
                    ast.unparse(node.args[2]) not in self.locals,
                    "expected a u64 input or account field",
                )
            if line.startswith("invoke("):
                check(
                    len(node.args) == 3 and isinstance(node.args[2], ast.List),
                    "invalid CPI payload",
                )
                for arg in node.args[2].elts:
                    check(
                        isinstance(arg, ast.Call) and len(arg.args) == 1 and not arg.keywords,
                        "invalid CPI argument",
                    )
                    kind = ast.unparse(arg.func)
                    value = arg.args[0]
                    if kind == "pubkey":
                        check(ast.unparse(value) in self.keys, "expected pubkey")
                    else:
                        check(kind in ("u8", "u64"), "expected u8 or u64 CPI argument")
                        if isinstance(value, ast.Constant):
                            check(
                                type(value.value) is int and 0 <= value.value < 1 << width(kind),
                                "bad CPI literal",
                            )
                        else:
                            key = ast.unparse(value)
                            check(
                                self.types.get(key) == kind,
                                "expected exact-width CPI value",
                            )
                            if key in self.locals:
                                arg.args[0] = ast.parse(self.locals[key].lo, mode="eval").body
                line = ast.unparse(node)
            self.out.append(line)
            return
        keytest = re.fullmatch(r"require ([\w.]+) (==|!=) ([\w.]+)(?: else (\d+))?", line)
        if keytest and keytest[1] in self.keys:
            a, op, b, err = keytest.groups()
            check(b in self.keys and (err is None or int(err) >= 16), "expected two keys")
            self.out.append(
                f"require {self.paths.get(a, a)} {op} {self.paths.get(b, b)}"
                + (" else " + err if err else "")
            )
            return
        if line in ("end", "done", "else"):
            check(self.saved, "unexpected block end")
            self.views = self.saved.pop()
        if line.startswith(("if ", "for ")) or line == "else":
            self.saved.append(self.views.copy())
        keybranch = re.fullmatch(r"if ([\w.]+) (==|!=) ([\w.]+)", line)
        if keybranch and keybranch[1] in self.keys:
            a, op, b = keybranch.groups()
            check(b in self.keys, "expected pubkeys")
            self.scopes.append(("if", self.types.copy(), self.locals.copy(), self.mutable.copy()))
            self.out.append(f"if {self.paths.get(a, a)} {op} {self.paths.get(b, b)}")
            return
        change = re.fullmatch(r"(push|truncate)\(([\w.]+),\s*(.+)\)", line)
        if change:
            op, key, expr = change.groups()
            arg = ast.parse(expr, mode="eval").body
            self.resize(op,key,lambda kind:self.expr(arg,kind),lambda:self.index(arg))
            return
        m = re.fullmatch(r"slice (\w+) = ([\w.]+)\[(.+?)\.\.(.+)\]", line)
        if m:
            name, key, a, b = m.groups()
            check(
                ident(name) not in self.types
                and name not in self.views
                and name not in self.objects,
                "duplicate slice",
            )
            v = self.view(key)
            lo, hi = [self.index(ast.parse(x.strip(), mode="eval").body) for x in (a, b)]
            self.out.extend([f"require {lo} <= {hi}", f"require {hi} <= {v.length}"])
            size = self.bind(f"{hi} - {lo}")
            start = self.bind(f"{v.offset} + {lo}")
            self.views[name] = View(
                v.kind,
                v.base,
                v.capacity,
                size,
                start,
                v.root or key,
                self.bind(f"{v.offset} + {hi}"),
            )
            return
        m = re.fullmatch(r"for (\w+) in 0\.\.len\(([\w.]+)\)", line)
        if m and self.group and m[2]==self.group[0]:
            def select(match):
                name=match[1]
                check(name in self.locals and name not in self.mutable and self.locals[name].kind=="u64","expected immutable u64 selector")
                return "select_key("+self.locals[name].lo+","
            for j,decl in enumerate(self.out):
                if decl.startswith("pda "):
                    self.out[j]=re.sub(r"\bselect_key\(\s*(\w+)\s*,",select,decl)
            key=ident(m[1])
            check(key not in self.types,"duplicate index")
            self.scopes.append(("for",self.types.copy(),self.locals.copy(),self.mutable.copy()))
            self.types[key]="u64"
            self.locals[key]=Value("u64",key)
            self.out.extend(["let __rbi_groups = group_count()",f"for {key} in 0..__rbi_groups limit {self.group[1]}"])
            return
        if m:
            v = self.view(m[2])
            if v.length.isdecimal():
                line = f"for {m[1]} in 0..{v.length}"
            else:
                key = self.bind(v.length)
                self.types[key] = "u64"
                self.locals[key] = Value("u64", key)
                line = f"for {m[1]} in 0..{key} limit {v.capacity}"
        m = re.fullmatch(r"([\w.]+)\[(.+?)\]\s*=\s*(.+)", line)
        if m:
            v = self.view(m[1])
            check("." in v.base, "cannot write input array")
            parts = self.address(v, self.index(ast.parse(m[2], mode="eval").body))
            if v.kind in {"i256","u256"}:
                check(not v.pitch,"expected wide scalar array")
                src=self.evaluate_wide(ast.parse(m[3],mode="eval").body,v.kind)
                for dest,(p,_) in zip(parts,self.field(src,v.kind)):
                    self.out.append(f"{dest} = {p}")
                return
            val = self.expr(ast.parse(m[3], mode="eval").body, v.kind)
            self.pack([(p, None) for p in parts], val)
            return
        check(line.partition("=")[0].strip() not in self.lengths, "cannot assign bounded length")
        super().statement(line)
