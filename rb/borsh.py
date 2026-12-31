"""Bounded Borsh suffixes for checked linked handlers and their typed clients."""

import json
import re

from .language import check

NAME = r"[A-Za-z][A-Za-z0-9_]*"
FIELD = re.compile(rf"({NAME}):(?:string\[([1-9][0-9]{{0,3}})\]|vec_string\[([1-9][0-9]{{0,2}}),([1-9][0-9]{{0,3}})\])")


def lower(source):
    """Keep the fixed IR unchanged. The linked ABI owns the suffix and its effects."""
    if "borsh" not in source:
        return source, None
    lines = source.splitlines(keepends=True)
    rows = [(i, line.partition("#")[0].strip()) for i, line in enumerate(lines)]
    rows = [(i, s) for i, s in rows if s]
    spec = None
    for n, (i, line) in enumerate(rows):
        head, *args = line.split()
        if head not in ("borsh", "store_borsh") or args[:1] == ["="]:
            continue
        if head == "borsh":
            check(spec is None and n and rows[n-1][1].split()[0] == "input"
                  and 1 <= len(args) <= 8, "expected one Borsh layout after input")
            fields, size = [], 0
            for arg in args:
                match = FIELD.fullmatch(arg)
                check(match, "expected name:string[bytes] or name:vec_string[items,bytes]")
                name, single, count, width = match.groups()
                check(name not in ("constructor", "prototype") and "__rbi_" not in name
                      and all(f["name"] != name for f in fields), "invalid or repeated Borsh field")
                if single:
                    fields.append(dict(name=name, kind="string", bytes=int(single)))
                    size += 4 + int(single)
                else:
                    fields.append(dict(name=name, kind="vec_string", items=int(count), bytes=int(width)))
                    size += 4 + int(count) * (4 + int(width))
            check(size <= 1024, "Borsh suffix exceeds 1024 bytes")
            spec = dict(fields=fields, maxBytes=size, store=None)
        else:
            check(spec and len(args) == 1 and re.fullmatch(rf"{NAME}\.{NAME}", args[0])
                  and n == len(rows)-2 and rows[-1][1] == "accept",
                  "store_borsh requires a layout and a final destination before accept")
            spec["store"] = args[0]
        lines[i] = "\n"
    return "".join(lines), spec


def validate(p, spec):
    check(p.input_size and p.input_size + spec["maxBytes"] <= 1232 and not p.remaining,
          "Borsh requires a fixed prefix and bounded total width")
    for field in spec["fields"]:
        name = field["name"]
        check(name not in p.inputs and name not in p.accounts and
              not any(k.startswith(name + "__rbi_") for k in p.inputs), "Borsh name collision")
    if not spec["store"]:
        return
    role, name = spec["store"].split(".")
    dst = p.accounts.get(role)
    width = spec["maxBytes"]
    check(dst and dst.flags == {"fresh", "mut"} and dst.alias is None and dst.size
          and dst.size >= width, "store_borsh requires a fresh writable PDA")
    off = 88 + dst.size - width
    check(all(dst.fields.get(f"{name}__rbi_span__{i}") == (off+i, "u8") for i in range(width)),
          "store_borsh requires an exact final u8 array")
    check(all(row[0] not in ("invoke", "close", "close_pda", "__rbi_close_owned")
              for _, row in p.body), "store_borsh cannot follow a user CPI or close")


def emit(a, prefix, spec, bad):
    """r6 cursor, r7 end, r8 string end, r9 vector count. Preserve r1/r2/r3/r5."""
    a.branch("<", 5, prefix, bad)
    a.branch(">", 5, prefix + spec["maxBytes"], bad)
    a.pointer(6, 3, 8 + prefix)
    a.pointer(7, 3, 8)
    a.alu("+", 7, 5, reg=True)

    def length(dst, limit):
        a.pointer(4, 6, 4)
        a.branch(">", 4, 7, bad, reg=True)
        a.load(dst, 6, 0, 4)
        a.alu("+", 6, 4)
        a.branch(">", dst, limit, bad)

    def string(limit):
        length(8, limit)
        a.alu("+", 8, 6, reg=True)
        a.branch(">", 8, 7, bad, reg=True)
        done, start, advance = a.label(), a.label(), a.label()
        two, three = a.label(), a.label()
        last, pair, triple = a.label(), a.label(), a.label()
        a.branch("==", 6, 8, done, reg=True)
        a.mark(start)
        a.load(0, 6, 0, 1)
        a.alu("+", 6, 1)
        a.branch("<", 0, 0x80, advance)
        a.branch("<", 0, 0xC2, bad)
        a.branch(">", 0, 0xF4, bad)
        a.mov(4, 8)
        a.alu("-", 4, 6, reg=True)
        a.branch("<", 0, 0xE0, two)
        a.branch("<", 0, 0xF0, three)

        def restrict(lead, op, bound):
            skip = a.label()
            a.branch("!=", 0, lead, skip)
            a.branch(op, 4, bound, bad)
            a.mark(skip)

        # Exclude overlong sequences, surrogate code points and values above U+10FFFF.
        a.branch("<", 4, 3, bad)
        a.load(4, 6, 0, 1)
        restrict(0xF0, "<", 0x90)
        restrict(0xF4, ">", 0x8F)
        a.jump(triple)
        a.mark(three)
        a.branch("<", 4, 2, bad)
        a.load(4, 6, 0, 1)
        restrict(0xE0, "<", 0xA0)
        restrict(0xED, ">", 0x9F)
        a.jump(pair)
        a.mark(two)
        a.branch("<", 4, 1, bad)
        a.jump(last)
        for label in (triple, pair, last):
            a.mark(label)
            a.load(0, 6, 0, 1)
            a.branch("<", 0, 0x80, bad)
            a.branch(">", 0, 0xBF, bad)
            a.alu("+", 6, 1)
        a.mark(advance)
        a.repeat_bounds[len(a.insns)] = limit
        a.branch("<", 6, 8, start, reg=True)
        a.mark(done)

    for field in spec["fields"]:
        if field["kind"] == "string":
            string(field["bytes"])
            continue
        length(9, field["items"])
        loop, end = a.label(), a.label()
        a.branch("==", 9, 0, end)
        a.mark(loop)
        string(field["bytes"])
        a.alu("-", 9, 1)
        a.repeat_bounds[len(a.insns)] = field["items"]
        a.branch("!=", 9, 0, loop)
        a.mark(end)
    a.branch("!=", 6, 7, bad, reg=True)


def store(c, spec):
    """The dispatcher consumed the entire suffix before the handler ran."""
    role, _ = spec["store"].split(".")
    check(role in c.created, "store_borsh requires create_pda")
    dst, width = c.p.accounts[role], spec["maxBytes"]
    c.sections.append(("store_borsh", len(c.insns)))
    c.write_sections.append((len(c.sections)-1, len(c.sections)))
    c.pointer(2, c.base(dst), 88 + dst.size - width)
    c.load(1, 10, c.in_data)
    c.load(3, 1, -8)
    c.alu("-", 3, c.p.input_size)
    c.check("<", 3, 4, 102)
    c.check(">", 3, width, 102)
    c.alu("+", 1, c.p.input_size)
    loop = c.label()
    c.mark(loop)
    c.load(4, 1, 0, 1)
    c.store(2, 0, 4, 1)
    c.alu("+", 1, 1)
    c.alu("+", 2, 1)
    c.alu("-", 3, 1)
    c.repeat_bounds[len(c.insns)] = width
    c.branch("!=", 3, 0, loop)


def encode(spec, args):
    """Encode fixture arguments using the same bounds as the linked program."""
    data = bytearray()
    for field in spec["fields"]:
        value = args[field["name"]]
        if field["kind"] == "vec_string":
            check(isinstance(value, list) and len(value) <= field["items"], "invalid Borsh vector")
            data.extend(len(value).to_bytes(4, "little"))
        else:
            value = [value]
        for item in value:
            check(isinstance(item, str), "expected Borsh string")
            raw = item.encode("utf-8")
            check(len(raw) <= field["bytes"], "Borsh string exceeds byte limit")
            data.extend(len(raw).to_bytes(4, "little"))
            data.extend(raw)
    return data


def typescript(spec):
    """Generate a dependency-free client specific to this suffix."""
    write, read = [], []
    for field in spec["fields"]:
        name, width = json.dumps(field["name"]), field["bytes"]
        if field["kind"] == "string":
            write.append(f"put(args[{name}], {width});")
            read.append(f"{name}: take({width}),")
        else:
            count = field["items"]
            write.append(f"list(args[{name}], {count}, {width});")
            read.append(f"{name}: vector({count}, {width}),")
    return r"""
function writeSuffix(args: Args) {
  const bytes: number[] = [];
  const u32 = (n: number) => bytes.push(n & 255, n >>> 8 & 255, n >>> 16 & 255, n >>> 24);
  function put(s: string, limit: number) {
    if (typeof s !== 'string' || s.length > limit || /[\uD800-\uDFFF]/u.test(s))
      throw RangeError('Borsh string');
    const raw = new TextEncoder().encode(s);
    if (raw.length > limit) throw RangeError('Borsh UTF-8 width');
    u32(raw.length);
    bytes.push(...raw);
  }
  function list(v: readonly string[], count: number, limit: number) {
    if (!Array.isArray(v) || v.length > count) throw RangeError('Borsh vector');
    u32(v.length);
    for (const s of v) put(s, limit);
  }
  """ + "\n  ".join(write) + r"""
  return Uint8Array.from(bytes);
}
function readSuffix(data: Uint8Array) {
  const v = new DataView(data.buffer, data.byteOffset, data.byteLength);
  const utf = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true});
  let at = 0;
  function length(limit: number) {
    const n = v.getUint32(at, true);
    at += 4;
    if (n > limit) throw RangeError('Borsh length');
    return n;
  }
  function take(limit: number) {
    const n = length(limit);
    if (at + n > data.length) throw RangeError('Borsh truncated');
    const s = utf.decode(data.subarray(at, at+n));
    at += n;
    return s;
  }
  function vector(count: number, limit: number) {
    return Array.from({length:length(count)}, () => take(limit));
  }
  const value = {
    """ + "\n    ".join(read) + r"""
  };
  if (at !== data.length) throw RangeError('Borsh trailing bytes');
  return value;
}"""
