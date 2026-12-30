"""RB 6.1, 7.0 and 7.1 statement records with interned operands and prefix expression trees."""
import ast
from struct import pack
from . import codec

MAGIC = b"RB\x06\x01"
EXTENDED = b"RB\x07\x00"
EXTENDED_71 = b"RB\x07\x01"
CHECKED = 1
TAIL_STORE = 2
ORDERED_PDAS = 4
RUNTIME_DATA = 8
LOOP_BREAK = 16
BOUNDED_WHILE = 32
WIDE_CALLS = 64
ZERO_TAIL = 128
CLOSE_OWNED = 256
WORD_LOG = 512
LOOKUP = 1024
OWNED_GROUP = 2048
TEXT_LOG = 4096
BYTE_STORE = 8192
WIDE_FLAGS = CLOSE_OWNED | WORD_LOG | LOOKUP | OWNED_GROUP | TEXT_LOG | BYTE_STORE
FAMILIES = (b"RB\x06", b"RB\x07")


def header(blob):
    if len(blob) > codec.MAX_SOURCE:
        raise ValueError("IR too large")
    if blob.startswith(MAGIC):
        return len(MAGIC), 0
    if blob.startswith((EXTENDED, EXTENDED_71)):
        wide = blob.startswith(EXTENDED_71)
        size = 6 if wide else 5
        if len(blob) < size:
            raise ValueError("truncated IR header")
        flags = int.from_bytes(blob[4:size], "little")
        if (wide != bool(flags & WIDE_FLAGS)
                or flags & ~(CHECKED | TAIL_STORE | ORDERED_PDAS | RUNTIME_DATA | LOOP_BREAK
                             | BOUNDED_WHILE | WIDE_CALLS | ZERO_TAIL | WIDE_FLAGS)
                or flags and not flags & CHECKED):
            raise ValueError("unsupported IR capabilities")
        if flags & BOUNDED_WHILE and not flags & LOOP_BREAK:
            raise ValueError("bounded while requires a checked exit")
        return size, flags
    if blob.startswith(b"RB") and len(blob) >= 4:
        raise ValueError(f"unsupported IR version {blob[2]}.{blob[3]}")
    raise ValueError("invalid IR")


HEADS = "program input account callee pda fn require if else end let var invoke accept STORE close prove invariant ensures for done move_lamports close_pda create_pda validate_pda break while __rbi_zero_tail __rbi_call __rbi_close_owned __rbi_log64".split()
HEADS.extend(("__rbi_lookup", "__rbi_endlookup", "__rbi_text"))
LEGACY_COUNT = HEADS.index('for')
OPS = [ast.Add,ast.Sub,ast.Mult,ast.Div,ast.Mod,ast.BitAnd,ast.BitOr,ast.BitXor,
       ast.Eq,ast.NotEq,ast.Lt,ast.LtE,ast.Gt,ast.GtE]
SIGNS = "+ - * / % & | ^ == != < <= > >=".split()

def _wide(row):
    return bool(row) and (row[0] == "__rbi_call" or (
        len(row) > 1 and row[0] == "fn" and isinstance(row[1], str)
        and row[1].startswith("__rbi_wide_")))


def _owned_group(row):
    return (len(row) > 6 and row[0] == "account" and row[2:4] == ["remaining", "group"]
            and row[6] == "owned")


def _runtime_data(row):
    if not row or row[0] != "account":
        return False
    from .language import runtime_data_modifier
    return runtime_data_modifier(row[2:])


def is_tail_store(row):
    """Recognize the physical store target, including redundant parentheses."""
    if not row or "=" not in row or row[0] in ("let", "var", "fn", "pda", "__rbi_call"):
        return False
    lhs = row[:row.index("=")]
    if not any("(" in word for word in lhs):
        return False
    from .language import expression
    target = expression(lhs)
    if not (isinstance(target, ast.Call) and isinstance(target.func, ast.Name)
            and target.func.id == "__rbi_store64" and target.args):
        return False
    region = target.args[0]
    if not (isinstance(region, ast.Call) and isinstance(region.func, ast.Name)
            and region.func.id == "tail"):
        return False
    if (target.keywords or len(target.args) != 2 or region.keywords or len(region.args) != 1
            or not isinstance(region.args[0], ast.Name)):
        raise ValueError("invalid tail store operands")
    return True


def encode(source,metadata=None,*,native_loops=False):
    return encode_typed(source, metadata, native_loops=native_loops)[0]


def encode_typed(source, metadata=None, *, native_loops=False, compact_predicates=False, signed_word=False,
                 byte_stores=False, skip_quotient_zeros=False, word_quotients=False, fused_borrow=False):
    from .language import expression
    from .frontend import lower
    from .wide import lower as lower_wide
    from .numeric import lower as lower_numeric
    models = []
    source, integer_layout = lower_numeric(source, models=models, compact_predicates=compact_predicates,
                                          signed_word=signed_word, byte_stores=byte_stores,
                                          skip_quotient_zeros=skip_quotient_zeros, word_quotients=word_quotients,
                                          fused_borrow=fused_borrow)
    source=lower_wide(lower(source,metadata,native_loops=native_loops or integer_layout is not None,
                          typed_spans=integer_layout is not None))
    if metadata is not None and integer_layout is not None:
        metadata["integerFields"]=integer_layout
    pool = {}
    def sym(s):
        i = pool.setdefault(s,len(pool))
        if i >= 65535: raise ValueError("symbol table full")
        return pack("<H",i)
    def tree(n):
        if isinstance(n,ast.Constant):
            if type(n.value) is int and 0<=n.value<2**64:return pack("<BQ",1,n.value)
            if isinstance(n.value,str):return b'\x02'+sym(n.value)
        if isinstance(n,ast.Name):return b'\x03'+sym(n.id)
        if isinstance(n,ast.Attribute):return b'\x04'+sym(n.attr)+tree(n.value)
        if isinstance(n,ast.List):return bytes([5,len(n.elts)])+b''.join(map(tree,n.elts))
        if isinstance(n,ast.Call) and not n.keywords:
            return bytes([6,len(n.args)])+tree(n.func)+b''.join(map(tree,n.args))
        if isinstance(n,ast.BinOp) and type(n.op) in OPS:
            return bytes([16+OPS.index(type(n.op))])+tree(n.left)+tree(n.right)
        if isinstance(n,ast.Compare) and len(n.ops)==1 and type(n.ops[0]) in OPS:
            return bytes([16+OPS.index(type(n.ops[0]))])+tree(n.left)+tree(n.comparators[0])
        raise ValueError("unsupported binary expression")
    records=bytearray()
    extended = integer_layout is not None
    flags = CHECKED if extended else 0
    for line,row in enumerate(codec.decode(codec.encode(source)),1):
        if not row:continue
        head=row[0] if row[0] in (HEADS[:14]+["close","prove","invariant","ensures","move_lamports","close_pda","create_pda"]) else "STORE"
        if row[0]=="for" or row==["done"]:head=row[0]
        if _owned_group(row):
            if not flags & CHECKED:
                raise ValueError("owned group requires checked integers")
            flags |= OWNED_GROUP
        if row[0] in ("__rbi_lookup", "__rbi_endlookup"):
            if not flags & CHECKED:
                raise ValueError("lookup requires checked integers")
            head = row[0]
            flags |= LOOKUP
        if row[0] == "while":
            if not flags & CHECKED:
                raise ValueError("while requires checked integers")
            flags |= BOUNDED_WHILE
            head = "while"
        if row[0] == "break":
            if row != ["break"] or not flags & CHECKED:
                raise ValueError("break requires checked integers and no operands")
            flags |= LOOP_BREAK
            head = "break"
        if row[0] == "__rbi_zero_tail" and "=" not in row:
            if not flags & CHECKED or len(row) != 2 or not row[1].isidentifier():
                raise ValueError("expected checked zero_tail account")
            flags |= ZERO_TAIL
            head = row[0]
        if row[0] == "__rbi_close_owned" and "=" not in row:
            if not flags & CHECKED or len(row) != 5 or not all(s.isidentifier() for s in row[1:]):
                raise ValueError("expected checked close_owned operands")
            flags |= CLOSE_OWNED
            head = row[0]
        if row[0] == "__rbi_text":
            if not flags & CHECKED:
                raise ValueError("text logging requires checked integers")
            flags |= TEXT_LOG
            head = row[0]
        if row[0] == "__rbi_log64":
            if not flags & CHECKED:
                raise ValueError("log64 requires checked integers")
            flags |= WORD_LOG
            head = row[0]
        if head == "STORE" and row[0] == "__rbi_store8":
            if not (byte_stores and flags & CHECKED):
                raise ValueError("byte store requires a checked record build")
            flags |= BYTE_STORE
        if head == "STORE" and is_tail_store(row):
            if not flags & CHECKED:
                raise ValueError("tail store requires checked integers")
            flags |= TAIL_STORE
        if _wide(row) and (flags & CHECKED or row[0] == '__rbi_call'):
            if not flags & CHECKED:
                raise ValueError("wide call requires checked integers")
            flags |= WIDE_CALLS
            head = row[0]
        if _runtime_data(row):
            if not flags & CHECKED:
                raise ValueError("runtime_data requires checked integers")
            flags |= RUNTIME_DATA
        if row[0] == "validate_pda" and "=" not in row:
            if not flags & CHECKED:
                raise ValueError("expected checked PDA validation")
            flags |= ORDERED_PDAS
            head = row[0]
        pre=row[1:] if head!="STORE" else row
        expr=post=[]
        if head in ("__rbi_log64","__rbi_text"):
            expr, pre = row, []
        elif head in ("require","prove","invariant","ensures","if","invoke","close","move_lamports","close_pda","create_pda"):
            expr,pre=pre,[]
            if head in ("invoke","close","move_lamports","close_pda","create_pda"):expr=row
            if head=="require" and "else" in expr:
                i=expr.index("else")
                expr,post=expr[:i],expr[i:]
        elif head in ("STORE","let","var","pda","fn","__rbi_call"):
            i=pre.index("=")+1
            pre,expr=pre[:i],pre[i:]
        if len(pre)+len(post)>65535: raise ValueError("statement too large")
        extended |= HEADS.index(head) >= LEGACY_COUNT
        records.extend(pack("<BIHHB",HEADS.index(head),line,len(pre),len(post),bool(expr)))
        records.extend(b''.join(map(sym,pre+post)))
        if expr:records.extend(tree(expression(expr)))
    if flags & WIDE_FLAGS:
        prefix = EXTENDED_71 + pack("<H", flags)
    else:
        prefix = EXTENDED + bytes([flags]) if extended else MAGIC
    blob=prefix+pack("<H",len(pool))+b''.join(pack("<H",len(s.encode()))+s.encode() for s in pool)+records
    if len(blob)>codec.MAX_SOURCE:raise ValueError("IR too large")
    return blob, models[0] if models else None

def _validate_while(rows):
    """Check each physical guard in its own lexical scope before compilation."""
    nesting = []
    active = [r for r in rows if r]
    for at, row in enumerate(active):
        op = row[0]
        if op in ("while", "for", "if"):
            nesting.append([op, row, False])
        elif op in ("done", "end"):
            if not nesting:
                raise ValueError("unexpected end in checked loop")
            tag, _, found = nesting.pop()
            if (op == "end") != (tag == "if") or (tag == "while" and not found):
                raise ValueError("invalid scope or missing bounded while guard")
        elif op == "require" and nesting and nesting[-1][0] == "while":
            test = row[1]
            _, loop, _ = nesting[-1]
            if (at >= 3 and active[at-3][0] == "if" and active[at-2] == ["break"]
                    and active[at-1] == ["end"] and len(row) == 2
                    and isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                    and test.left.id == loop[1] and len(test.ops) == 1
                    and isinstance(test.ops[0], ast.Lt)
                    and isinstance(test.comparators[0], ast.Constant)
                    and test.comparators[0].value == int(loop[-1]) - 1):
                nesting[-1][2] = True
    if nesting:
        raise ValueError("unclosed scope in bounded while")


def decode(blob):
    pos, flags = header(blob)
    legacy = blob.startswith(MAGIC)
    def take(n):
        nonlocal pos
        pos+=n
        if pos>len(blob):raise ValueError("truncated IR")
        return blob[pos-n:pos]
    def num(n=2):return int.from_bytes(take(n),"little")
    pool=[take(num()).decode() for _ in range(num())]
    def sym():
        i=num()
        if i>=len(pool):raise ValueError("invalid symbol")
        return pool[i]
    def tree(depth=0):
        nonlocal count
        count+=1
        if count>256 or depth>128:raise ValueError("IR expression limit")
        child=lambda:tree(depth+1)
        tag=num(1)
        if tag==1:return ast.Constant(num(8))
        if tag==2:return ast.Constant(sym())
        if tag==3:return ast.Name(sym(),ast.Load())
        if tag==4:
            attr=sym()
            return ast.Attribute(child(),attr,ast.Load())
        if tag in (5,6):
            size=num(1)
            if tag==5:return ast.List([child() for _ in range(size)],ast.Load())
            return ast.Call(child(),[child() for _ in range(size)],[])
        if 16<=tag<16+len(OPS):
            op=OPS[tag-16]()
            if tag<24:return ast.BinOp(child(),op,child())
            return ast.Compare(child(),[op],[child()])
        raise ValueError("invalid expression opcode")
    rows=[]
    has_tail_store = False
    while pos<len(blob):
        tag,line,n,m,has=num(1),num(4),num(),num(),num(1)
        if tag>=len(HEADS) or not len(rows)<line<=codec.MAX_SOURCE or has>1:
            raise ValueError("invalid statement record")
        if legacy and tag >= LEGACY_COUNT:
            raise ValueError("extended statement requires RB 7.0, rebuild from source")
        head=HEADS[tag]
        pre,post=[sym() for _ in range(n)],[sym() for _ in range(m)]
        count=0
        expr=[tree()] if has else []
        if head == "__rbi_call" and not (len(pre) == 3 and pre[2] == "="
                and all(k.isidentifier() for k in pre[:2]) and pre[0] != pre[1]
                and len(expr) == 1 and isinstance(expr[0], ast.Call)):
            raise ValueError("malformed wide call")
        if head == "__rbi_zero_tail" and (len(pre) != 1 or not pre[0].isidentifier()):
            raise ValueError("invalid zero_tail operands")
        if head == "__rbi_close_owned" and (len(pre) != 4 or not all(s.isidentifier() for s in pre)):
            raise ValueError("invalid close_owned operands")
        if head == "validate_pda" and not (
            len(pre) in (1, 3) and pre[0].isidentifier()
            and (len(pre) == 1 or pre[1] == "." and pre[2].isidentifier())
        ):
            raise ValueError("invalid PDA validation operands")
        if head in ("done", "break") and pre:raise ValueError("invalid loop terminator")
        if head == "__rbi_lookup" and not (
            len(pre) >= 7 and all(k.isidentifier() for k in pre[:5])
            and pre[3] in ("offset", "field") and pre[5].isdigit() and pre[6].isdigit()
            and (len(pre)-7) % 3 == 0
        ):
            raise ValueError("invalid lookup operands")
        if head == "__rbi_endlookup" and pre:
            raise ValueError("invalid lookup terminator")
        if head == "while" and not (
            len(pre) == 6 and pre[0].isidentifier() and pre[1:5] == ["in","0",".","."]
            and pre[5].isascii() and pre[5].isdigit() and 2 <= int(pre[5]) < 2**31
        ):
            raise ValueError("invalid bounded while record")
        if head=="for" and (len(pre) not in (6,8) or pre[1:5]!=["in","0",".","."]
                            or not pre[-1].isascii() or not pre[-1].isdigit()
                            or (len(pre)==8 and (not pre[5].isidentifier() or pre[6]!="limit"))):
            raise ValueError("invalid loop operands")
        if head in ("invoke","close","move_lamports","close_pda","create_pda"):
            if not expr or not isinstance(expr[0],ast.Call) or not isinstance(expr[0].func,ast.Name) or expr[0].func.id!=head:
                raise ValueError("invalid CPI")
        if head == "__rbi_text" and (pre or not expr or not valid_text(expr[0])):
            raise ValueError("invalid text log")
        if head == "__rbi_log64" and (pre or not expr or not valid_word_log(expr[0])):
            raise ValueError("invalid log64 operands")
        if has != (head in ("__rbi_log64","__rbi_text","__rbi_call","if","require","prove","invariant","ensures","STORE","pda","fn","let","var","invoke","close","move_lamports","close_pda","create_pda")) or (post and head!="require"):
            raise ValueError("invalid operands")
        if head in ("invoke","require","prove","invariant","ensures","if","close") and pre:raise ValueError("unexpected prefix")
        if head=="STORE" and (not pre or pre[0] in (HEADS[:14]+["__rbi_log64","__rbi_text","__rbi_call","__rbi_zero_tail","__rbi_close_owned","while","break","close","prove","invariant","ensures","move_lamports","close_pda","create_pda"])):raise ValueError("invalid store")
        if head == "STORE" and is_tail_store(pre):
            has_tail_store = True
        rows.extend([()]*(line-len(rows)-1))
        rows.append(([] if head=="STORE" else [head])+pre+expr+post)
    ordered = any(row and row[0] == "validate_pda" and "=" not in row for row in rows)
    if ordered != int(bool(flags & ORDERED_PDAS)):
        raise ValueError("inconsistent ordered PDA validation")
    if any(row and row[0] == "while" for row in rows) != bool(flags & BOUNDED_WHILE):
        raise ValueError("inconsistent bounded while capability")
    if flags & BOUNDED_WHILE:
        _validate_while(rows)
    if any(row == ["break"] for row in rows) != bool(flags & LOOP_BREAK):
        raise ValueError("inconsistent loop break capability")
    if any(row and row[0] == "__rbi_zero_tail" and "=" not in row for row in rows) != bool(flags & ZERO_TAIL):
        raise ValueError("inconsistent zero_tail capability")
    if any(row and row[0] == "__rbi_close_owned" for row in rows) != bool(flags & CLOSE_OWNED):
        raise ValueError("inconsistent close_owned capability")
    if any(row and row[0] == "__rbi_text" for row in rows) != bool(flags & TEXT_LOG):
        raise ValueError("inconsistent text log capability")
    if any(row and row[0] == "__rbi_log64" for row in rows) != bool(flags & WORD_LOG):
        raise ValueError("inconsistent log64 capability")
    if any(row and row[0] in ("__rbi_lookup", "__rbi_endlookup") for row in rows) != bool(flags & LOOKUP):
        raise ValueError("inconsistent lookup capability")
    if any(_owned_group(row) for row in rows) != bool(flags & OWNED_GROUP):
        raise ValueError("inconsistent owned group capability")
    if any(row and row[0] == "__rbi_store8" for row in rows) != bool(flags & BYTE_STORE):
        raise ValueError("inconsistent byte store capability")
    if has_tail_store != bool(flags & TAIL_STORE):
        raise ValueError("inconsistent tail store capability")
    if (any(r and r[0] == "__rbi_call" for r in rows) and not flags & CHECKED
            or (bool(flags & CHECKED) and any(map(_wide, rows))) != bool(flags & WIDE_CALLS)):
        raise ValueError("inconsistent wide call capability")
    if any(map(_runtime_data, rows)) != bool(flags & RUNTIME_DATA):
        raise ValueError("inconsistent runtime_data capability")
    markers = sum(row[:2] == ["let", "__rbi_marker"] for row in rows)
    if markers != int(bool(flags & CHECKED)):
        raise ValueError("inconsistent checked integer mode, rebuild from source")
    return rows


def valid_text(node):
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "__rbi_text" and not node.keywords and len(node.args) in (1,3)
            and (len(node.args)==1 or isinstance(node.args[1], ast.Name))):
        return False
    try:
        return all(isinstance(x, ast.Constant) and isinstance(x.value, str) and len(x.value) <= 240
                   and bytes.fromhex(x.value).decode().encode().hex() == x.value for x in node.args[::2])
    except ValueError:
        return False


def valid_word_log(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "__rbi_log64" and not node.keywords and len(node.args) == 5
            and all(isinstance(arg, ast.Name) or (
                isinstance(arg, ast.Constant) and type(arg.value) is int
                and 0 <= arg.value < 1 << 64) for arg in node.args))
