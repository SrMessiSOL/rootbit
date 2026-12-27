"""Checked four-limb scalar fields. No implicit narrowing to the two-limb backend."""

import ast
from .numeric import Lower, MARK, TYPES
from .wide import M
from .language import check

B = 1 << 32
QUADS = {"i256", "u256"}


class QuadLower(Lower):
    field_types = TYPES | QUADS

    def field(self, key, t):
        if t in QUADS:
            return [(key + MARK + str(i), "u64") for i in range(4)]
        return super().field(key, t)

    def read(self, key):
        check(self.types.get(key) not in QUADS, "unsupported 256-bit expression")
        return super().read(key)

    def split_words(self, parts):
        return [self.bind(expr, True) for p in parts for expr in (f"{p} % {B}", f"{p} / {B}")]

    def complement(self, x, sign):
        self.out.append(f"if {sign} == 1")
        carry = "1"
        for v in x:
            tmp = self.bind(f"{B - 1} - {v} + {carry}")
            self.out.append(f"{v} = {tmp} % {B}")
            carry = self.bind(f"{tmp} / {B}")
        self.out.append("end")

    def finish_words(self, dst, t, x):
        for i, (field, _) in enumerate(self.field(dst, t)):
            self.out.append(f"{field} = {x[2 * i]} + {x[2 * i + 1]} * {B}")

    def long_op(self, dst, t, a, b, op):
        # Base 2^32 keeps each multiply-accumulate within one unsigned word.
        x, y = self.split_words(a), self.split_words(b)
        signed = t == "i256"
        if signed:
            sx, sy = [self.flag(f"{v[-1]} >= {B // 2}") for v in (x, y)]
            self.complement(x, sx)
            self.complement(y, sy)
            sign = self.bind(f"{sx} ^ {sy}")
        z = [self.bind("0", True) for _ in range(8)]
        if isinstance(op, ast.Mult):
            for i, v in enumerate(x):
                carry = "0"
                for j, w in enumerate(y[: 8 - i]):
                    r = z[i + j]
                    tmp = self.bind(f"{v} * {w} + {r} + {carry}")
                    self.out.append(f"{r} = {tmp} % {B}")
                    carry = self.bind(f"{tmp} / {B}")
                self.guard(f"{carry} == 0")
                if i:
                    self.out.append(f"if {v} != 0")
                    self.guard("(" + " | ".join(y[8 - i :]) + ") == 0")
                    self.out.append("end")
        else:
            self.guard("(" + " | ".join(y) + ") != 0")
            # Both operands fit a machine word. Keep the same checked sign
            # and MIN / -1 rules as the full-width path below.
            remainder = (
                [self.bind("0", True) for _ in range(8)] if isinstance(op, ast.Mod) else None
            )
            self.out.append("if (" + " | ".join(x[2:] + y[2:]) + ") == 0")
            lhs = self.bind(f"{x[0]} + {x[1]} * {B}")
            rhs = self.bind(f"{y[0]} + {y[1]} * {B}")
            for dest, symbol in [(z, "/"), (remainder, "%")]:
                if dest:
                    tmp = self.bind(f"{lhs} {symbol} {rhs}")
                    self.out.extend([f"{dest[0]} = {tmp} % {B}", f"{dest[1]} = {tmp} / {B}"])
            self.out.append("else")
            # Restoring division. After k steps z is the remainder of the
            # k-bit prefix, so shifting it never needs a 257th bit.
            # Align the dividend by whole words and omit leading zero bits.
            steps = self.bind("256", True)
            self.serial += 1
            self.out.extend([f"for {MARK}align{self.serial} in 0..7", f"if {x[-1]} == 0"])
            for j in range(7, 0, -1):
                self.out.append(f"{x[j]} = {x[j - 1]}")
            self.out.extend([f"{x[0]} = 0", f"{steps} = {steps} - 32", "end", "done"])
            bound = self.bind(steps)
            self.out.append(f"for {MARK}bit{self.serial} in 0..{bound} limit 256")
            carry = "0"
            for v in x + z:
                tmp = self.bind(f"{v} * 2 + {carry}")
                self.out.append(f"{v} = {tmp} % {B}")
                carry = self.bind(f"{tmp} / {B}")
            carry = "1"
            diff = []
            for r, w in zip(z, y):
                tmp = self.bind(f"{r} + {B - 1} - {w} + {carry}")
                diff.append(tmp)
                carry = self.bind(f"{tmp} / {B}")
            self.out.append(f"if {carry} == 1")
            for r, d in zip(z, diff):
                self.out.append(f"{r} = {d} % {B}")
            self.out.extend([f"{x[0]} = {x[0]} + 1", "end", "done"])
            if remainder:
                self.out.extend(f"{r} = {v}" for r, v in zip(remainder, z))
            self.out.extend(f"{r} = {v}" for r, v in zip(z, x))
            self.out.append("end")
            x = remainder
        if signed:
            self.guard(f"{z[-1]} <= {B // 2 - 1} + {sign}")
            self.out.append(f"if {z[-1]} == {B // 2}")
            self.guard("(" + " | ".join(z[:-1]) + ") == 0")
            self.out.append("end")
        if isinstance(op, ast.Mod):
            z = x
            if signed:
                sign = sx
        if signed:
            self.complement(z, sign)
        self.finish_words(dst, t, z)

    def cast_field(self, dst, t, node):
        check(
            len(node.args) == 1 and not node.keywords and ast.unparse(node.func) == t,
            "expected explicit conversion",
        )
        k = ast.unparse(node.args[0])
        src = self.types.get(k)
        check(
            src in self.field_types and ("." in dst or dst.startswith(MARK) or dst in self.mutable),
            "expected scalar field conversion",
        )
        if src in QUADS:
            words = [self.bind(p) for p, _ in self.field(k, src)]
            if t in QUADS:
                if src != t:
                    self.guard(f"{words[3]} < {1 << 63}")
                for (p, _), w in zip(self.field(dst, t), words):
                    self.out.append(f"{p} = {w}")
                return
            neg = "0"
            if src == "i256":
                neg = self.flag(f"{words[-1]} >= {1 << 63}")
                chunks = self.split_words(words)
                self.complement(chunks, neg)
                words = [self.bind(f"{a} + {b} * {B}") for a, b in zip(chunks[::2], chunks[1::2])]
            self.guard(f"({words[2]} | {words[3]}) == 0")
            self.write(dst, self.fitted(t, words[0], words[1], neg))
        else:
            val = self.read(k)
            if t == "u256" and val.neg != "0":
                self.guard(f"{val.neg} == 0")
            chunks = self.split_words([val.lo, val.hi, "0", "0"])
            if val.neg != "0":
                self.complement(chunks, val.neg)
            self.finish_words(dst, t, chunks)

    def wide_call(self, n, t):
        import copy

        obj, key = self.target(n)
        definition = self.funcs[key]
        call = definition.signature.resolve(n, t, obj, self.current_line)
        check(
            t == call.signature.result
            and key not in self.calls
            and len(self.calls) < 12,
            "invalid or recursive wide function",
        )
        self.budget -= 1
        check(self.budget >= 0, "function budget exceeded")
        args = {}
        for name, kind, arg in call.arguments():
            check(kind in QUADS, "expected wide function parameter")
            args[name] = self.evaluate_wide(arg, kind)
        if obj:
            args["self"] = obj

        class Substitute(ast.NodeTransformer):
            def visit_Name(self, node):
                check(node.id in args, "wide functions require explicit parameters")
                return ast.parse(args[node.id], mode="eval").body

            def visit_Call(self, node):
                check(
                    isinstance(node.func, ast.Name) and not node.keywords,
                    "expected direct function call",
                )
                node.args = [self.visit(a) for a in node.args]
                return node

        self.calls.append(key)
        self.typed_calls.append(call)
        result = self.evaluate_wide(Substitute().visit(copy.deepcopy(definition.body)), t)
        self.calls.pop()
        return result

    def evaluate_wide(self, n, t):
        if isinstance(n, ast.Call) and hasattr(self, "funcs") and self.target(n)[1] in self.funcs:
            return self.wide_call(n, t)
        k = ast.unparse(n)
        if self.types.get(k) == t:
            return k
        self.serial += 1
        tmp = MARK + "tmp" + str(self.serial)
        self.types[tmp] = t
        for p, _ in self.field(tmp, t):
            self.out.append(f"var {p} = 0")
        # Scope intermediate limbs so consecutive expressions reuse the stack.
        self.out.append("if 1 == 1")
        if isinstance(n, ast.Subscript) and hasattr(self, "views"):
            v = self.view(ast.unparse(n.value))
            check(v.kind == t and not v.pitch, "expected wide scalar array")
            parts = self.address(v, self.index(n.slice))
            for (p, _), value in zip(self.field(tmp, t), parts):
                self.out.append(f"{p} = {value}")
        elif isinstance(n, ast.Constant) and type(n.value) == int:
            check(0 <= n.value < 1 << (255 if t == "i256" else 256), "wide literal overflow")
            for i, (p, _) in enumerate(self.field(tmp, t)):
                self.out.append(f"{p} = {(n.value >> (64 * i)) & M}")
        elif isinstance(n, ast.Call):
            self.cast_field(tmp, t, n)
        else:
            self.arithmetic(tmp, t, n)
        self.out.append("end")
        return tmp

    def statement(self, line):
        import re
        from .language import ident

        local = re.fullmatch(r"(var|let)\s+(\w+)\s*:\s*([iu]256)\s*=\s*(.+)", line)
        if local:
            mode, k, t, expr = local.groups()
            check(
                ident(k) not in self.types and k not in self.field_types,
                "duplicate or reserved local",
            )
            node = ast.parse(expr, mode="eval").body
            check(sum(1 for _ in ast.walk(node)) <= 128, "expression too large")
            value = self.evaluate_wide(node, t)
            self.types[k] = t
            if mode == "var":
                self.mutable.add(k)
            for (p, _), (v, _) in zip(self.field(k, t), self.field(value, t)):
                self.out.append(f"{mode} {p} = {v}")
            return
        cond = re.fullmatch(r"if ([\w.]+) (==|!=) 0", line)
        if cond and self.types.get(cond[1]) in QUADS:
            self.scopes.append(("if", self.types.copy(), self.locals.copy(), self.mutable.copy()))
            words = [p for p, _ in self.field(cond[1], self.types[cond[1]])]
            self.out.append("if (" + " | ".join(words) + ") " + cond[2] + " 0")
            return
        dst, sep, expr = line.partition("=")
        dst = dst.strip()
        t = self.types.get(dst)
        if sep and t in self.field_types and ("." in dst or dst in self.mutable):
            node = ast.parse(expr.strip(), mode="eval").body
            check(sum(1 for _ in ast.walk(node)) <= 128, "expression too large")
            if t in QUADS:
                if isinstance(node, ast.BinOp):
                    return self.arithmetic(dst, t, node)
                src = self.evaluate_wide(node, t)
                for (p, _), (v, _) in zip(self.field(dst, t), self.field(src, t)):
                    self.out.append(f"{p} = {v}")
                return
            if isinstance(node, ast.Call) and node.args and self.infer(node.args[0]) in QUADS:
                src = self.evaluate_wide(node.args[0], self.infer(node.args[0]))
                node.args[0] = ast.parse(src, mode="eval").body
                return self.cast_field(dst, t, node)
        return super().statement(line)

    def arithmetic(self, dst, t, node):
        check(
            isinstance(node, ast.BinOp)
            and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod)),
            "expected checked 256-bit binary arithmetic",
        )

        def limbs(n):
            k = self.evaluate_wide(n, t)
            check(self.types.get(k) == t, "expected same-width fields")
            return [p for p, _ in self.field(k, t)]

        a, b = limbs(node.left), limbs(node.right)
        if isinstance(node.op, (ast.Mult, ast.Div, ast.Mod)):
            return self.long_op(dst, t, a, b, node.op)
        sub = isinstance(node.op, ast.Sub)
        carry = "0"
        results = []
        for x, y in zip(a, b):
            # x - y = x + ~y + 1. Start subtraction with carry set.
            if sub:
                y = self.bind(f"{M} - {y}")
            if sub and not results:
                carry = "1"
            room = self.bind(f"{M} - {y}")
            z = self.bind("0", True)
            nxt = self.bind("0", True)
            self.out.extend(
                [
                    f"if {x} > {room}",
                    f"{z} = {x} - {room} - 1",
                    f"{nxt} = 1",
                    "else",
                    f"{z} = {x} + {y}",
                    "end",
                ]
            )
            if carry != "0":
                self.out.extend(
                    [
                        f"if {carry} == 1",
                        f"if {z} == {M}",
                        f"{z} = 0",
                        f"{nxt} = 1",
                        "else",
                        f"{z} = {z} + 1",
                        "end",
                        "end",
                    ]
                )
            results.append(z)
            carry = nxt
        if t == "u256":
            self.guard(f"{carry} == {int(sub)}")
        else:
            sa, sb, sz = [self.flag(f"{v[-1]} >= {1 << 63}") for v in (a, b, results)]
            self.out.append(f"if {sa} {'!=' if sub else '=='} {sb}")
            self.guard(f"{sa} == {sz}")
            self.out.append("end")
        for (p, _), v in zip(self.field(dst, t), results):
            self.out.append(f"{p} = {v}")
