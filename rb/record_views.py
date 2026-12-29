"""Checked, lexical loans of packed records in declared account byte regions.

A loan selects a single record. The index is evaluated once and the region
bounds are checked before member access. Unaligned short fields use a
read-modify-write window wholly contained in that record. An optional
fixed u8 store addresses the member directly.
"""

import ast
from dataclasses import dataclass
import re

from .codec import MAX_SOURCE
from .language import MAX_ACCOUNT_DATA, check, ident

# Private typed expressions. These disappear before physical IR encoding.
READ_I128 = "__rbi_view_read_i128"
WRITE_I128 = "__rbi_view_write_i128"
STORE_U8 = "__rbi_view_store8"
_NUMERIC = {"u8", "u16", "u32", "u64", "u128", "i128"}


@dataclass(frozen=True)
class Member:
    offset: int
    width: int
    kind: str


@dataclass(frozen=True)
class Layout:
    fields: dict[str, Member]
    width: int


def _width(kind):
    if kind == "pubkey":
        return 32
    m = re.fullmatch(r"opaque([1-9][0-9]{0,7})", kind)
    if m:
        return int(m[1])
    check(re.fullmatch(r"[ui](8|16|32|64|128|256)", kind), "expected packed account layout")
    return int(kind[1:]) // 8


def _layout(fields, *, fixed_data=False):
    members = {}
    pos = 0
    for i, word in enumerate(fields):
        key, sep, kind = word.partition(":")
        check(sep and ident(key) not in members, "duplicate or invalid packed member")
        width = _width(kind)
        members[key] = Member(pos, width, kind)
        pos += width
        large = fixed_data and i+1 == len(fields) and kind.startswith("opaque")
        check(pos <= (MAX_ACCOUNT_DATA if large else 32767 - 88), "packed account too large")
    return Layout(members, pos)


@dataclass(frozen=True)
class Loan:
    account: str
    region: str | None
    origin: int
    pos: str
    layout: Layout
    mutable: bool
    byte_stores: bool = False

    def member(self, key):
        check(key in self.layout.fields, "unknown record field " + key)
        return self.layout.fields[key]

    def at(self, offset):
        return str(int(self.pos) + offset) if self.pos.isdecimal() else f"{self.pos} + {offset}"

    def empty(self, key):
        f = self.member(key) if key else Member(0, self.layout.width, "")
        check(f.width <= 256, "is_zero span exceeds 256 bytes")
        return f"is_zero({self.account}, {self.at(self.origin + f.offset)}, {f.width})"

    def zero_range(self, first, last):
        a, b = self.member(first), self.member(last)
        width = b.offset + b.width - a.offset
        check(1 <= width <= 256, "expected ascending packed span up to 256 bytes")
        return f"is_zero({self.account}, {self.at(self.origin + a.offset)}, {width})"

    def window(self, key):
        f = self.member(key)
        check(f.kind in _NUMERIC, "expected unsigned or i128 member")
        start = min(f.offset, self.layout.width - 8)
        # One word may straddle the last member. Move its start to the left
        # to keep reads and writes inside the record, even on the final item.
        shift = 8 * (f.offset - start)
        return f, start, shift

    def read(self, key):
        f = self.member(key)
        check(f.kind in _NUMERIC, "expected unsigned or i128 member")
        load = f"load{f.width * 8}({self.account}, {self.at(self.origin + f.offset)})"
        if f.kind == "i128":
            return f"{READ_I128}({load})"
        return load if f.width >= 8 else f"{f.kind}({load})"

    def write(self, key, rhs, tmp):
        check(self.mutable, "assignment through shared record view")
        f, start, shift = self.window(key)
        lines = [f"let {tmp}:{f.kind} = {rhs}"]
        region = f"tail({self.account})" if self.region is None else f"{self.account}.{self.region}"
        if self.byte_stores and f.kind == "u8":
            # Keep the checked RHS capture. Never narrow an unchecked expression.
            lines.append(f"{STORE_U8}({region}, {self.pos} + {f.offset}, {tmp})")
            return lines
        target = f"store64({region}, {self.pos} + "
        if f.width == 16:
            if f.kind == "i128":
                bits = tmp + "bits"
                lines.append(f"let {bits}:u128 = {WRITE_I128}({tmp})")
                tmp = bits
            lines.append(f"{target}{start}, u64({tmp} % {1 << 64}))")
            lines.append(f"{target}{start + 8}, u64({tmp} / {1 << 64}))")
        elif f.width == 8:
            lines.append(f"{target}{start}, {tmp})")
        else:
            word = tmp + "word"
            lines.append(
                f"let {word}:u64 = load64({self.account}, {self.at(self.origin + start)})"
            )
            terms = [f"u64({tmp}) * {1 << shift}"]
            if shift:
                terms.append(f"{word} % {1 << shift}")
            top = shift + 8 * f.width
            if top < 64:
                terms.append(f"({word} - {word} % {1 << top})")
            lines.append(f"{target}{start}, {' + '.join(terms)})")
        return lines


_OPEN = re.compile(
    r"view\s+(mut\s+)?(\w+)\s*=\s*(?:(\w+)\.(\w+)|tail\s*\(\s*(\w+)\s*\))\[(.+)\]\s+as\s+(\w+)"
)
_MEMBER = re.compile(r"(?<![\w.])(\w+)\s*\.\s*(\w+)")
_EMPTY = re.compile(r"\bis_zero\s*\(\s*(\w+)(?:\s*\.\s*(\w+))?\s*\)")
_ZERO_RANGE = re.compile(r"\bis_zero\s*\(\s*(\w+)\.(\w+)\s*\.\.\s*(\w+)\s*\)")
_WRITE = re.compile(r"(\w+)\s*\.\s*(\w+)\s*=(?!=)\s*(.+)")
_RAW_READ = r"\b(?:load8|load16|load32|load64|load128|is_zero|key_at|key_matches)\b"
_PREFIX = "rbpackedtmp"


def _check_index(index):
    """Require raw reads to be captured, without reserving scalar names."""
    if not re.search(_RAW_READ + r"|\bstore64\b", index):
        return
    try:
        tree = ast.parse(index.strip(), mode="eval")
    except SyntaxError as exc:
        raise ValueError("invalid record index") from exc
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            check(not re.fullmatch(_RAW_READ + r"|store64", node.func.id),
                  "capture byte offsets before viewing")


def _read(text, loans):
    def empty(m):
        return loans[m[1]].empty(m[2]) if m[1] in loans else m[0]

    def member(m):
        return loans[m[1]].read(m[2]) if m[1] in loans else m[0]

    def zero_range(m):
        check(m[1] in loans, "expected packed record")
        return loans[m[1]].zero_range(m[2], m[3])

    return _MEMBER.sub(member, _EMPTY.sub(empty, _ZERO_RANGE.sub(zero_range, text)))


def expand(source, *, byte_stores=False):
    """Normalize typed records to checked primitives for the entry analyzer."""
    if not re.search(
        r"(?m)^\s*(?:record\s+\w+|view\s+(?:mut\s+)?\w+\s*=|endview\s*(?:#.*)?$)", source
    ):
        return source
    check(len(source) <= MAX_SOURCE and _PREFIX not in source, "reserved packed view prefix")
    rows = [line.partition("#")[0].strip() for line in source.splitlines()]
    bindings = set()
    declarations = set()
    for s in rows:
        if re.match(r"input\s", s):
            fields = re.findall(r"(\w+)\s*:", s)
            bindings.update(fields)
            declarations.update(fields)
        m = re.match(
            r"(?:program|struct|record|account|callee|let|var|for|slice|(?:native )?fn)\s+(\w+)", s
        )
        if m:
            bindings.add(m[1])
            if not s.startswith(("record ", "record\t")):
                declarations.add(m[1])
    records, accounts, loans = {}, {}, {}
    blocks = []
    out = []
    size = 0
    executable = False
    for line, s in enumerate(rows, 1):
        if not s:
            continue
        try:
            words = s.split()
            op = words[0]
            if op in ("account", "record") and any(w.startswith("...") for w in words[2:]):
                merged = words[:2]
                used = set()
                for item in words[2:]:
                    if item.startswith("..."):
                        ref = item[3:]
                        check(ref in records, "expected earlier packed record")
                        items = (k + ":" + v.kind for k, v in records[ref].fields.items())
                    else:
                        items = (item,)
                    for field in items:
                        if ":" in field:
                            key = field.partition(":")[0]
                            check(key not in used, "duplicate composed field")
                            used.add(key)
                        merged.append(field)
                words = merged
                s = " ".join(words)
                check(len(s) + size <= MAX_SOURCE, "packed fields exceed source budget")
            if op == "record" and len(words) >= 2 and words[1].isidentifier():
                check(out and out[0].startswith("program "), "missing program")
                check(not blocks and not executable, "late record definition")
                name = ident(words[1])
                check(
                    name not in records
                    and name not in declarations
                    and not re.fullmatch(r"[iu]\d+|opaque\d+", name),
                    "duplicate or reserved record",
                )
                record = _layout(words[2:])
                check(record.width >= 8, "record must hold at least eight bytes")
                records[name] = record
                continue
            if op == "account" and len(words) > 1:
                accounts[words[1]] = words[2:]
            if op in ("fn", "native") and "=" not in s:
                blocks.append(("fn", ""))
            if op in ("if", "for", "while"):
                blocks.append(("for" if op == "while" else op, ""))
            if op in ("else", "end", "done", "endfn"):
                tag = {"else": "if", "end": "if", "done": "for", "endfn": "fn"}[op]
                check(blocks and blocks[-1][0] == tag, "record view crosses control flow")
                if op != "else":
                    blocks.pop()
            m = _OPEN.fullmatch(s)
            tmp = _PREFIX + str(line)
            if m:
                mut, name, root, region, suffix, index, kind = m.groups()
                if suffix:
                    root = suffix
                check(not any(b == "fn" for b, _ in blocks), "record views require entry scope")
                check(
                    ident(name) not in bindings
                    and name not in loans
                    and name
                    not in {
                        "is_zero",
                        "load8",
                        "load16",
                        "load32",
                        "load64",
                        "load128",
                        "store64",
                        "data_len",
                        "clock_slot",
                        "clock_unix_timestamp",
                        "mul_div_floor",
                        "len",
                    }
                    and not re.fullmatch(r"[iu]\d+", name),
                    "record view shadows name",
                )
                check(kind in records and root in accounts, "unknown record or account")
                parts = accounts[root]
                check(
                    all(
                        ":" in w or w in {"mut", "owned", "signer", "prefix", "grow"} for w in parts
                    ),
                    "expected named packed account fields",
                )
                header = _layout([w for w in parts if ":" in w],
                                 fixed_data=not {"prefix", "grow"}.intersection(parts))
                if suffix:
                    check(header.width and set(parts).intersection({"prefix", "grow"}),
                          "tail requires a prefix or grow account")
                else:
                    check(region in header.fields and header.fields[region].kind.startswith("opaque"),
                          "expected opaque account field")
                check(
                    not mut or {"mut", "owned"} <= set(parts),
                    "mutable view requires writable owned account",
                )
                check(
                    not any(
                        (mut or other.mutable) and (root, region) == (other.account, other.region)
                        for other in loans.values()
                    ),
                    "overlapping exclusive record view",
                )
                layout = records[kind]
                if suffix:
                    origin = header.width
                    length = tmp + "bytes"
                    capacity = f"{length} / {layout.width}"
                    guards = [f"let {length}:u64 = data_len({root}) - {origin}",
                              f"require {length} % {layout.width} == 0"]
                else:
                    f = header.fields[region]
                    origin = f.offset
                    capacity, remainder = divmod(f.width, layout.width)
                    check(capacity and not remainder, "region must hold whole records")
                    guards = []
                _check_index(index)
                expansion = [
                    f"let {tmp}index:u64 = {_read(index, loans)}",
                    *guards,
                    f"require {tmp}index < {capacity}",
                    f"let {tmp}:u64 = {tmp}index * {layout.width}",
                ]
                pos = tmp
                if not suffix and re.fullmatch(r"0|[1-9][0-9]{0,9}", index) and int(index) < capacity:
                    pos = str(int(index) * layout.width)
                    expansion = []
                direct = byte_stores and not suffix and not {"prefix", "grow"}.intersection(parts)
                loans[name] = Loan(root, region, origin, pos, layout, bool(mut), direct)
                blocks.append(("view", name))
                executable = True
            elif s == "endview":
                check(blocks and blocks[-1][0] == "view", "unexpected endview")
                del loans[blocks.pop()[1]]
                continue
            elif loans:
                check(
                    op
                    not in (
                        "accept",
                        "account",
                        "callee",
                        "pda",
                        "struct",
                        "record",
                        "fn",
                        "native",
                        "input",
                        "slice",
                        "with",
                    ),
                    "invalid declaration or exit during loan",
                )
                check(
                    not re.search(
                        r"\b(?:invoke|zero_tail|store64|push|truncate|close|close_owned|create_pda|close_pda|move_lamports)\s*\(",
                        s,
                    ),
                    "effect during record view",
                )
                for loan in loans.values():
                    if loan.mutable:
                        raw = (
                            _RAW_READ + r"(?:\s*\))*\s*\(\s*(?:\(\s*)*"
                            + re.escape(loan.account)
                            + r"\b"
                        )
                        check(not re.search(raw, s), "raw access during mutable record view")
                write = _WRITE.fullmatch(s)
                if write and write[1] in loans:
                    expansion = loans[write[1]].write(write[2], _read(write[3], loans), tmp)
                else:
                    expansion = [_read(s, loans)]
            else:
                if op not in (
                    "program",
                    "checked",
                    "account",
                    "callee",
                    "pda",
                    "struct",
                    "fn",
                    "native",
                    "input",
                    "endfn",
                ) and not any(tag == "fn" for tag, _ in blocks):
                    executable = True
                expansion = [s]
            size += sum(len(row) + 1 for row in expansion)
            check(size <= MAX_SOURCE, "record expansion exceeds source budget")
            out.extend(expansion)
        except ValueError as exc:
            raise ValueError(f"line {line}: {exc}") from exc
    check(not loans, "unclosed record view")
    return "\n".join(out)
