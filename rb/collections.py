"""Bounded collections share the existing packed field ABI and checked scalar IR."""

import re
from dataclasses import dataclass
from .language import check, ident
from .features import PREFIX, QUOTED

PATH = r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?"
ATOM = rf"(?:{PATH}|\d+)"
AT = PREFIX + "at"


@dataclass(frozen=True)
class View:
    root: str
    capacity: int
    length: str
    start: str = "0"
    end: str = ""


class Collections:
    def __init__(self, guards, typed_spans=False):
        self.typed_spans = typed_spans
        self.g = guards
        self.views = {}
        self.lengths = {}
        self.scopes = []

    def register(self, base, kind, count, length):
        if length:
            check(kind in ("u8", "u64"), "bounded arrays require u8 or u64")
            check(self.g.types.get(length) == "u64", "declare the u64 length before the array")
            check(length not in self.lengths, "length must belong to one array")
            self.lengths[length] = base
            self.g.guards.append(f"require {length} <= {count}")
        if count > 64:
            check(kind in ("u8", "u64"), "large arrays require u8 or u64")
        if kind in ("u8", "u64"):
            self.views[base] = View(base, count, length or str(count))

    def lower(self, line):
        out = []

        def capture(expr):
            name = self.g.temp()
            out.append(f"let {name} = {expr}")
            return name

        def view(base):
            check(base in self.views, "unknown numeric collection " + base)
            v = self.views[base]
            if v.end:
                out.append(f"require {v.end} <= {self.views[v.root].length}")
            return v

        def length(m):
            return m[0] if m[0].startswith('"') else view(m[1]).length

        def address(v, pos):
            return f"{AT}({v.root}__0, {v.capacity}, {pos})"

        def access(m):
            if m[0].startswith('"') or m[1] not in self.views:
                return m[0]
            v = self.views[m[1]]
            if not v.end and v.length.isdecimal() and v.capacity <= 64 and not self.typed_spans:
                return m[0]
            v = view(m[1])
            index = capture(m[2])
            out.append(f"require {index} < {v.length}")
            return address(v, index if not v.end else f"{v.start} + {index}")

        if self.views and "len(" in line:
            line = re.sub(QUOTED + rf"|\blen\(({PATH})\)", length, line)
        match = re.fullmatch(rf"slice (\w+) = ({PATH})\[({ATOM})\.\.({ATOM})\]", line)
        if match:
            name, base, lo, hi = match.groups()
            v = view(base)
            check(
                ident(name) not in self.views and name not in self.g.types, "duplicate slice name"
            )
            lo, hi = capture(lo), capture(hi)
            out.extend([f"require {lo} <= {hi}", f"require {hi} <= {v.length}"])
            size = capture(f"{hi} - {lo}")
            start = capture(f"{v.start} + {lo}")
            end = capture(f"{v.start} + {hi}")
            self.views[name] = View(v.root, v.capacity, size, start, end)
            return out
        match = re.fullmatch(rf"for (\w+) in 0\.\.({PATH})(?: limit (\d+))?", line)
        if match:
            index, expr, cap = match.groups()
            if not cap:
                candidates = [v.capacity for v in self.views.values() if v.length == expr]
                check(candidates, "runtime range requires limit N or a bounded array length")
                cap = str(min(candidates))
            name = capture(expr)
            line = f"for {index} in 0..{name} limit {cap}"
        if line.startswith(("if ", "for ")):
            self.scopes.append(self.views.copy())
        if line in ("end", "else", "done") and self.scopes:
            self.views = self.scopes[-1].copy()
            if line != "else":
                self.scopes.pop()
        if re.match(rf"^({PATH})\s*=(?!=)", line):
            check(
                line.split("=")[0].strip() not in self.lengths,
                "use push or truncate to change length",
            )
        line = re.sub(QUOTED + rf"|\b({PATH})\[({ATOM})\]", access, line)
        change = re.fullmatch(rf"(push|truncate)\(({PATH}),\s*(.+)\)", line)
        if change:
            op, base, arg = change.groups()
            v = view(base)
            check(
                v.root == base and "." in base and v.length in self.lengths,
                "resize requires bounded account array",
            )
            if op == "push":
                out.extend(
                    [
                        f"require {v.length} < {v.capacity}",
                        f"{address(v, v.length)} = {arg}",
                        f"{v.length} = {v.length} + 1",
                    ]
                )
            else:
                n = capture(arg)
                out.extend([f"require {n} <= {v.length}", f"{v.length} = {n}"])
            return out
        return out + [line]
