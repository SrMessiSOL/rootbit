"""Bounded collections share the existing packed field ABI and checked scalar IR."""

import ast
import re
from dataclasses import dataclass
from .language import check, ident
from .features import PREFIX, QUOTED

PATH = r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?"
ATOM = rf"(?:{PATH}|\d+)"
AT = PREFIX + "at"
KEY_AT = PREFIX + "key_at"


@dataclass(frozen=True)
class View:
    root: str
    capacity: int
    length: str
    start: str = "0"
    end: str = ""


class Collections:
    def __init__(self, guards, typed_spans=False, native=False):
        self.keys = {}
        self.native = native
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
            check(kind in ("u8", "u64", "pubkey"), "unsupported large array element")
        if kind == "pubkey":
            self.keys[base] = count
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
            if m[0].startswith('"'):
                return m[0]
            if m[1] in self.keys:
                if m[2].isdecimal():
                    return m[0]
                return f"{KEY_AT}({m[1]}__0, {self.keys[m[1]]}, {m[2]})"
            if m[1] not in self.views:
                return m[0]
            v = self.views[m[1]]
            if not v.end and v.length.isdecimal() and v.capacity <= 64 and not self.typed_spans:
                if m[2].isdecimal() or not self.native:
                    return m[0]
                # Legacy expansion checks indexes before arithmetic. Keep
                # the order even if a preceding subexpression would trap.
                if re.search(r"[(]|[+*/%\-]\s*\w", line[:m.start()]):
                    index = capture(m[2])
                    out.append(f"require {index} < {v.capacity}")
                    return address(v, index)
                # A fixed span has no runtime length. The backend validates
                # and bounds-checks the address before every load or store.
                return address(v, m[2])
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


def key_intervals(rows):
    """Protect complete key statements and the surrounding single-test loop."""
    lines = set()
    for i, (line, row) in enumerate(rows):
        if KEY_AT in row or any(isinstance(n, ast.Name) and n.id == KEY_AT
                                for t in row if isinstance(t, ast.expr) for n in ast.walk(t)):
            lines.add(line)
            if (i and i + 1 < len(rows) and rows[i-1][1][0] == "for"
                    and rows[i+1][1] == ["done"]):
                lines.update((rows[i-1][0], rows[i+1][0]))
    return lines


def emit_key_scan(c, name, limit, end):
    """A read-only prefix exclusion, with r2 holding the checked nonzero length."""
    tail = c.p.body[c.body_index+1:c.body_index+3]
    if len(tail) != 2 or tail[1][1] != ["done"]:
        return False
    row = tail[0][1]
    if row[0] != "require" or len(row) not in (2, 4):
        return False
    test = row[1]
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1
            and isinstance(test.ops[0], ast.NotEq) and len(test.comparators) == 1):
        return False
    probe, key = test.left, test.comparators[0]
    if c.indexed_key(key):
        probe, key = key, probe
    if not (c.indexed_key(probe) and isinstance(key, ast.Attribute)):
        return False
    table, off, _, count, index = c.indexed_span(probe, key=True)
    other, offset, kind = c.field(key)
    if not (table and table.reg and other.reg and limit <= count and kind == "pubkey"
            and isinstance(index, ast.Name) and index.id == name):
        return False
    code = 13
    if len(row) == 4:
        if not (row[2] == "else" and row[3].isdigit() and 16 <= int(row[3]) <= 0x7fffffff):
            return False
        code = int(row[3])
    fail = c.error(c.abi_errors.get("custom."+str(code), code))
    # No store or call can change either key. Both bases are validated
    # account registers. Keep the first word outside the back edge. Only
    # read the remaining words on a prefix match. r0 stays the input base.
    loop, advance = c.label(), c.label()
    c.mov(5, table.reg)
    c.alu("*", 2, 32)
    c.alu("+", 2, 5, reg=True)
    c.load(4, other.reg, offset)
    c.mark(loop)
    c.load(3, 5, off)
    c.branch("!=", 3, 4, advance, reg=True)
    for i in (8, 16, 24):
        c.load(3, 5, off+i)
        c.load(1, other.reg, offset+i)
        c.branch("!=", 3, 1, advance, reg=True)
    c.jump(fail)
    c.mark(advance)
    c.alu("+", 5, 32)
    c.repeat_bounds[len(c.insns)] = limit-1
    c.branch("<", 5, 2, loop, reg=True)
    c.mark(end)
    return True


def compact_branches(lines):
    """Recover complete constant-index families under a dominating input guard.

    Only immutable scalar inputs qualify. The cost cutoff leaves tiny
    families expanded. Never infer an index from a changing account field.
    """
    inputs, arrays, bounds = set(), {}, {}
    out = []
    depth = loops = i = 0
    while i < len(lines):
        line = lines[i]
        words = line.split()
        if not words:
            i += 1
            continue
        if len(words) >= 2 and words[0] in ("input", "account"):
            prefix = "" if words[0] == "input" else words[1]+"."
            for word in words[1:]:
                field, _, kind = word.partition(":")
                if not prefix and kind in ("u8", "u64"):
                    inputs.add(field)
                m = re.fullmatch(r"(u8|u64|pubkey)\[(\d+)\]", kind)
                if m:
                    arrays[prefix+field] = (m[1], int(m[2]))
        guard = re.fullmatch(r"require (\w+) < (\d+)(?: else \d+)?", line)
        if depth == 0 and guard and guard[1] in inputs:
            bounds[guard[1]] = int(guard[2])
        start = re.fullmatch(r"if (\w+) (==|>) 0", line)
        if not loops and start and start[1] in bounds and 4 <= bounds[start[1]] <= 64:
            name, op = start.groups()
            n = bounds[name]
            # All branches must consist of exactly the same statements,
            # except for the selector and matching literal array subscripts.
            step = i+1
            nested = 0
            while step < len(lines) and step-i <= 32:
                current = lines[step]
                if current == "end":
                    if not nested:
                        break
                    nested -= 1
                if current == "else" and not nested:
                    break
                if current.startswith("if "):
                    nested += 1
                step += 1
            body = lines[i+1:step]
            size = len(body)+2
            if (step < len(lines) and lines[step] == "end" and body
                    and i+n*size <= len(lines) and _uniform(lines, i, name, op, body, n, arrays)):
                if op == "==":
                    out.extend(s.replace("[0]", "["+name+"]") for s in body)
                    i += n*size
                    continue
                # Only a read-only exclusion can move into the scan. A
                # mutable selector or changing body could change early exits.
                match = re.fullmatch(rf"require ({PATH}) != ({PATH})\[0\](?: else \d+)?", body[0])
                if (len(body) == 1 and match and "." in match[1]
                        and arrays.get(match[2]) == ("pubkey", n)):
                    it = PREFIX+"scan"+str(i)
                    out.extend([f"for {it} in 0..{name} limit {n}",
                                body[0].replace("[0]", "["+it+"]"), "done"])
                    i += n*size
                    continue
        if words[0] in ("for", "while"):
            loops += 1
        if line == "done":
            loops -= 1
        if words[0] in ("if", "for", "while"):
            depth += 1
        if line in ("end", "done"):
            depth -= 1
        out.append(line)
        i += 1
    return out


def _uniform(lines, at, name, op, body, count, arrays):
    refs = set()
    for row in body:
        if '"' in row or "(" in row or not (row in ("else", "end") or row.startswith(("if ", "require "))
                or re.match(r"^\w+\.\w+\[0\] = [^=]", row)):
            return False
        found = re.findall(rf"\b({PATH})\[0\]", row)
        if len(found) != row.count("[") or row.count("[") != row.count("]"):
            return False
        refs.update(found)
    if not refs or any(arrays.get(root, (None, 0))[1] != count for root in refs):
        return False
    for j in range(count):
        block = [f"if {name} {op} {j}", *(s.replace("[0]", f"[{j}]") for s in body), "end"]
        if lines[at:at+len(block)] != block:
            return False
        at += len(block)
    return True
