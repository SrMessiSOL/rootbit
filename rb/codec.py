"""Lossless token encoding for the Rootbit 0.5 source format (comments omitted)."""
import json
import re
from struct import pack

MAGIC = b"RB\x05"
WORDS = ("program input account signer mut owned token callee pda fn let var "
         "require if else end accept invoke write read sign write_sign "
         "u8 u64 pubkey + - * / % & | ^ == != < > <= >= = : . ( ) [ ] ,").split()
TOKENS = {word: number for number, word in enumerate(WORDS, 1)}
NAME, NUMBER, STRING = 253, 254, 255
LEX = re.compile(r'\s+|#.*|"(?:[^"\\]|\\.)*"|[A-Za-z_]\w*|0[xX][a-fA-F0-9]+|0[bB][01]+|[0-9]+|==|!=|>=|<=|.', re.ASCII)
MAX_SOURCE = 1 << 20


def encode(text):
    if len(text) > MAX_SOURCE:
        raise ValueError("source too large")
    out = bytearray(MAGIC)
    for number, line in enumerate(text.splitlines(), 1):
        for token in LEX.findall(line):
            if token.startswith("#"):
                break
            if token.isspace():
                continue
            if token in TOKENS:
                out.append(TOKENS[token])
            elif token[0].isdigit():
                if len(token) > 66 or int(token, 0) >= 1 << 64:
                    raise ValueError(f"line {number}: literal outside u64")
                out.extend(pack("<BQ", NUMBER, int(token, 0)))
            else:
                if token.startswith('"') and len(token) >= 2:
                    data, code = json.loads(token).encode(), STRING
                elif token.isascii() and token.isidentifier():
                    data, code = token.encode(), NAME
                else:
                    raise ValueError(f"line {number}: unexpected token {token!r}")
                if len(data) > 255:
                    raise ValueError(f"line {number}: name or string too long")
                out.extend((code, len(data)))
                out.extend(data)
        out.append(0)
    if len(out) > MAX_SOURCE:
        raise ValueError("packed program too large")
    return bytes(out)


def decode(blob):
    from . import ir
    if blob.startswith(b'RB') and not blob.startswith(MAGIC):return ir.decode(blob)
    if len(blob) > MAX_SOURCE or not blob.startswith(MAGIC):
        raise ValueError("expected a Rootbit 0.5 binary")
    pos, lines, row = len(MAGIC), [], []

    def take(n):
        nonlocal pos
        pos += n
        if pos > len(blob):
            raise ValueError("truncated Rootbit operand")
        return blob[pos-n:pos]

    while pos < len(blob):
        code = take(1)[0]
        if code == 0:
            lines.append(row)
            row = []
        elif code <= len(WORDS):
            row.append(WORDS[code - 1])
        elif code == NUMBER:
            row.append(str(int.from_bytes(take(8), "little")))
        elif code in (NAME, STRING):
            value = take(take(1)[0]).decode()
            if code == NAME and (not value.isascii() or not value.isidentifier() or value in TOKENS):
                raise ValueError("invalid identifier in binary")
            # The expression parser reads Python literals. It treats JSON
            # surrogate pairs as two code points, so keep Unicode intact.
            row.append(value if code == NAME else json.dumps(value, ensure_ascii=False))
        else:
            raise ValueError(f"unknown binary token {code}")
    if row:
        raise ValueError("missing line terminator")
    return lines
