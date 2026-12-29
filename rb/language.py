"""Declarations, expressions and structured statements for Rootbit 0.5."""
import ast
import keyword
from dataclasses import dataclass, field
from .codec import decode, TOKENS

SPL22 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
SPL = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
SIZES = {"u32": 4, "u8": 1, "u64": 8, "pubkey": 32}
MAX_ACCOUNT_DATA = 10 * 1024 * 1024
META = {"key": (8, "pubkey"), "owner": (40, "pubkey"), "lamports": (72, "u64"),
        "size": (80, "u64"), "is_signer": (1, "u8"), "is_writable": (2, "u8")}
TOKEN_FIELDS = {"mint": (88, "pubkey"), "authority": (120, "pubkey"),
                "delegate": (164,"pubkey"), "delegated_amount": (209,"u64"), "balance": (152, "u64"), "status": (196, "u8"),
                "delegate_option": (160, "u32"), "close_authority_option": (217, "u32")}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def ident(word):
    check(word.isidentifier() and not keyword.iskeyword(word) and word not in TOKENS,
          f"invalid or reserved name '{word}'")
    return word


def address(value):
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    check(isinstance(value, str) and 32 <= len(value) <= 44, "expected quoted base58 address")
    n = 0
    for ch in value:
        check(ch in alphabet, "invalid base58 address")
        n = n * 58 + alphabet.index(ch)
    raw = bytes(len(value) - len(value.lstrip("1"))) + n.to_bytes((n.bit_length()+7)//8, "big")
    check(len(raw) == 32, "expected a 32-byte address")
    return raw


def expression(words):
    if len(words)==1 and isinstance(words[0],ast.expr):return words[0]
    try:
        node = ast.parse(" ".join(words), mode="eval").body
    except (SyntaxError, RecursionError) as exc:
        raise ValueError("malformed expression") from exc
    check(sum(1 for _ in ast.walk(node)) <= 256, "expression too complex")
    return node


def fields(tokens, base, *, fixed_data=False):
    result, pos = {}, base
    names=set()
    check(len(tokens) % 3 == 0, "expected fields such as amount:u64")
    for i in range(0, len(tokens), 3):
        name, sep, kind = tokens[i:i+3]
        check(name not in names,"duplicate field")
        names.add(name)
        if kind.startswith("opaque") and kind[6:].isdecimal():
            width=int(kind[6:])
            check(name.isidentifier() and not keyword.iskeyword(name) and name not in META
                  and base == 88 and sep == ":" and 0 < width <= MAX_ACCOUNT_DATA,
                  "invalid opaque region")
            if fixed_data and i+3 == len(tokens):
                # A checked byte offset lives in a register. Only the start
                # of the last opaque field is a store displacement.
                check(pos <= 32767 and pos-base+width <= MAX_ACCOUNT_DATA, "layout too large")
                result[name] = (pos, kind)
                return result, pos-base+width
            result[name]=(pos,kind)
            pos+=width
            continue
        check(sep == ":" and kind in SIZES and kind != "u32", "expected field type u8, u64 or pubkey")
        check(name.isidentifier() and not keyword.iskeyword(name) and name not in result,
              f"invalid or duplicate field '{name}'")
        result[name] = (pos, kind)
        pos += SIZES[kind]
    check(pos <= 32767, "layout too large")
    return result, pos - base


@dataclass
class Account:
    name: str
    flags: set = field(default_factory=set)
    fields: dict = field(default_factory=dict)
    size: int | None = None
    target: bytes | None = None
    reg: int | None = None
    slot: int | None = None
    interface: str | None = None
    alias: str | None = None
    minimum: int = 0
    grow_from: int | None = None
    pinned: bytes | None = None

    def lookup(self, key):
        check(key in self.fields or key in META, f"unknown field '{self.name}.{key}'")
        return self.fields.get(key, META.get(key))


PLAIN_DATA_FLAGS = frozenset({"mut", "owned", "signer", "runtime_data"})
ACCOUNT_FLAGS = PLAIN_DATA_FLAGS | {
    "prefix", "grow", "token", "allow_frozen", "token2022", "mint2022", "clockvar", "rentvar", "fresh"
}


def runtime_data_modifier(words):
    """Read the account flag prefix only, never fields or alias/interface names."""
    for i, word in enumerate(words):
        if word not in ACCOUNT_FLAGS or (i + 1 < len(words) and words[i + 1] == ":"):
            return False
        if word == "runtime_data":
            return True
    return False


def check_runtime_data(flags, fields):
    if "runtime_data" in flags:
        check(fields and {"mut", "owned"} <= flags <= PLAIN_DATA_FLAGS,
              "runtime_data requires fixed mutable owned data")


class Program:
    def __init__(self, blob):
        self.name = None
        self.inputs, self.accounts, self.functions = {}, {}, {}
        self.input_size = 0
        self.pdas, self.body = [], []
        self.contracts = []
        self.names = set()
        self.group={}
        self.remaining = None
        self.has_input = False
        from . import ir
        self.binary_ir = blob.startswith(ir.FAMILIES)
        self.checked_integers = bool(ir.header(blob)[1] & ir.CHECKED) if self.binary_ir else False
        for line, words in enumerate(decode(blob), 1):
            if not words:
                continue
            try:
                self.parse_row(line, words)
            except (ValueError, IndexError, SyntaxError) as exc:
                raise ValueError(f"line {line}: {exc or 'malformed declaration'}") from exc
        check(self.name and self.body and self.body[-1][1] == ["accept"], "missing final accept")
        if any("runtime_data" in a.flags for a in self.accounts.values()):
            # Recheck the effect boundary even for programs loaded directly from IR.
            check(self.checked_integers and not self.remaining and not self.group and all(
                not a.target and not a.alias and not a.interface and not a.pinned
                and a.flags <= PLAIN_DATA_FLAGS
                for a in self.accounts.values()
            ), "runtime_data requires plain checked accounts")
            forbidden = {"invoke", "__rbi_text", "__rbi_log64", "move_lamports", "close", "close_pda", "__rbi_close_owned", "create_pda", "prove"}
            check(not self.contracts and not any(row[0] in forbidden for _, row in self.body),
                  "runtime_data permits data-only effects without proofs")
        for a in self.accounts.values():
            if a.interface:
                check(a.interface in self.accounts and "token_interface" in self.accounts[a.interface].flags,"expected token interface")
        if self.remaining and self.remaining[2] in ("lookup", "owned_group"):
            check(self.checked_integers and len(self.accounts) <= 32
                  and len(self.accounts) + self.remaining[1] <= 255,
                  "lookup requires at most 32 fixed and 255 total accounts")
        else:
            check(len(self.accounts) + (self.remaining[1] if self.remaining else 0) <= 32, "at most 32 accounts")

    def declare(self, word):
        check(ident(word) not in self.names, f"duplicate name '{word}'")
        self.names.add(word)
        return word

    def parse_row(self, line, words):
        head, tail = words[0], words[1:]
        if self.name is None:
            check(head == "program" and len(tail) == 1, "start with program NAME")
            self.name = ident(tail[0])
            return
        if head in ("invariant","ensures"):
            check(not self.body and self.binary_ir,"place contracts before executable statements in binary IR")
            self.contracts.append((line,head,expression(tail)))
            return
        if head not in ("program", "input", "account", "callee", "pda", "fn"):
            self.body.append((line, words))
            return
        check(not self.body, "declarations must precede statements")
        if head == "input":
            check(not self.has_input, "duplicate input")
            self.has_input = True
            self.inputs, self.input_size = fields(tail, 0)
            for name in self.inputs:
                self.declare(name)
        elif head == "account":
            check(tail, "expected an account name")
            check(not self.remaining, "remaining signers must be last")
            a = Account(self.declare(tail.pop(0)))
            if len(tail)==2 and tail[0]=="alias":
                check(tail[1] in self.accounts and not self.accounts[tail[1]].alias,"alias requires earlier full account")
                a.alias=tail[1]
                self.accounts[a.name]=a
                return
            if len(tail)==2 and tail[0]=="pinned":
                a.pinned=address(ast.literal_eval(tail[1]))
                self.accounts[a.name]=a
                return
            if tail[:2]==["remaining","group"]:
                from .groups import declare
                declare(self,a.name,tail)
                return
            if tail[:1]==["remaining"] and tail[1:2]!=[":"]:
                if len(tail) == 3 and tail[1] == "lookup":
                    check(tail[2].isdigit() and 1 <= int(tail[2]) <= 255, "invalid lookup capacity")
                    self.remaining = (a.name, int(tail[2]), "lookup")
                    return
                check(len(tail)==3 and tail[1] in {"signers","readonly","writable"} and tail[2].isdigit() and 1<=int(tail[2])<=16,"expected signer limit 1..16")
                self.remaining=(a.name,int(tail[2]),tail[1])
                return
            while tail and tail[0] in ACCOUNT_FLAGS and tail[1:2] != [":"]:
                flag = tail.pop(0)
                check(flag not in a.flags, f"duplicate modifier {flag}")
                a.flags.add(flag)
                if flag == "grow" and tail[:1] == ["from"] and tail[1:2] != [":"]:
                    check(self.checked_integers and len(tail)>1 and tail[1].isdecimal(),
                          "grow from requires a checked byte length")
                    a.grow_from = int(tail[1])
                    del tail[:2]
            check_runtime_data(a.flags, tail)
            if "grow" in a.flags:
                check(tail and {"owned","mut"} <= a.flags <= {"grow","mut","owned","signer"},"grow needs owned mutable layout")
            if "prefix" in a.flags:
                check(tail and a.flags <= {"prefix","mut","owned","signer"},"invalid prefix layout")
            if tail and tail[0] in ("token_any","mint_any") and tail[1:2]!=[":"]:
                check(len(tail)==2 and a.flags <= {"mut","allow_frozen"},"invalid interface layout")
                kind,a.interface=tail
                check(kind=="token_any" or "allow_frozen" not in a.flags,"mint cannot be frozen")
                a.flags.add(kind)
                a.fields=TOKEN_FIELDS if kind=="token_any" else {"supply":(124,"u64"),"decimals":(132,"u8")}
                self.accounts[a.name]=a
                return
            if "allow_frozen" in a.flags:
                check(a.flags - {"mut","signer","allow_frozen"} in ({"token"},{"token2022"}),"allow_frozen requires token layout")
            if "rentvar" in a.flags:
                check(not tail and a.flags=={"rentvar"},"rentvar is read only")
                a.fields={"per_byte":(88,"u64")}
                a.size=17
            elif "clockvar" in a.flags:
                check(not tail and a.flags=={"clockvar"},"clockvar is read only")
                a.fields={"slot":(88,"u64"),"epoch":(104,"u64"),"unix_timestamp":(120,"u64")}
                a.size=40
            elif "mint2022" in a.flags:
                check(not tail and a.flags<={"mint2022","mut"},"invalid mint layout")
                a.fields={"supply":(124,"u64"),"decimals":(132,"u8")}
            elif "token2022" in a.flags:
                check(not tail and not a.flags.intersection({"owned","token"}), "invalid token2022 layout")
                a.fields=TOKEN_FIELDS
            elif "token" in a.flags:
                check(not tail and "owned" not in a.flags, "token accounts have a fixed layout and owner")
                a.fields, a.size = TOKEN_FIELDS, 165
            elif tail:
                a.fields, a.size = fields(tail, 88, fixed_data=self.checked_integers and
                                          a.flags <= {"owned", "mut", "signer"})
                if "prefix" in a.flags or "grow" in a.flags:
                    a.minimum,a.size=a.size,None
                    if a.grow_from is not None:
                        check(0 <= a.grow_from < a.minimum, "grow from must increase the data length")
                check(not (a.fields.keys() & META.keys()), "field shadows account metadata")
            self.accounts[a.name] = a
        elif head == "callee":
            check(not self.remaining, "remaining signers must be last")
            if len(tail)==2 and tail[1]=="token_interface":
                name=self.declare(tail[0])
                self.accounts[name]=Account(name,flags={"token_interface"})
                return
            check(len(tail) == 2 and tail[1].startswith('"'), 'expected callee NAME "base58"')
            name = self.declare(tail[0])
            self.accounts[name] = Account(name, target=address(ast.literal_eval(tail[1])))
        elif head == "pda":
            if len(tail)>=5 and tail[1]=="." and tail[3]=="=":
                tail=[tail[0]+"."+tail[2]]+tail[3:]
            check(len(tail) >= 3 and tail[1] == "=", 'expected pda NAME = ["prefix", signerAccount.key]')
            seeds = expression(tail[2:])
            check(isinstance(seeds, ast.List) and 1 <= len(seeds.elts) <= 15, "expected 1 to 15 PDA seeds")
            self.pdas.append((line, tail[0], seeds.elts))
        elif head == "fn":
            check("=" in tail, "expected fn f(a, b) = expression")
            sep = tail.index("=")
            decl = expression(tail[:sep])
            check(isinstance(decl, ast.Call) and isinstance(decl.func, ast.Name) and not decl.keywords
                  and all(isinstance(p, ast.Name) for p in decl.args), "expected fn NAME(parameters)")
            name = self.declare(decl.func.id)
            params = [ident(p.id) for p in decl.args]
            check(len(params) == len(set(params)), "duplicate parameter")
            body = expression(tail[sep+1:])
            for node in ast.walk(body):
                if isinstance(node, ast.Name):
                    check(node.id in params or node.id in self.functions, "functions use only parameters and earlier functions")
                check(isinstance(node, (ast.Name, ast.Constant, ast.Call, ast.BinOp, ast.operator, ast.Load)),
                      "expected a numeric function")
            self.functions[name] = (params, body)
        else:
            raise ValueError("duplicate program declaration")

