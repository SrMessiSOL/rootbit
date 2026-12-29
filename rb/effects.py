"""Ordered account contracts for direct invocations. No physical offsets."""

import ast
from dataclasses import dataclass
from .language import check


@dataclass(frozen=True)
class AccountRole:
    name: str
    writable: bool
    signer: bool
    owned: bool
    token: bool
    runtime_data: bool = False
    layout: str = ""
    binding: str = ""
    remaining: str = ""
    capacity: int = 0


@dataclass(frozen=True)
class Derivation:
    account: str
    seeds: tuple
    external: bool
    line: int


@dataclass(frozen=True)
class Invocation:
    program: str
    metas: tuple
    payload: tuple
    line: int
    node: ast.Call


def derive(s, line):
    name, sep, text = s[4:].partition("=")
    tree = ast.parse(text.strip(), mode="eval").body
    check(sep and isinstance(tree, ast.List) and tree.elts, "expected PDA seeds")
    first = tree.elts[0]
    external = isinstance(first, ast.Call) and ast.unparse(first.func) == "program_id"
    return Derivation(name.strip(), tuple(ast.unparse(x) for x in tree.elts), external, line)


def cpi_role(item):
    """Check the same restricted call syntax in source and decoded IR."""
    check(isinstance(item, ast.Call) and isinstance(item.func, ast.Name)
          and not item.keywords and item.args and isinstance(item.args[0], ast.Name),
          "invalid CPI account permission")
    mode, name = item.func.id, item.args[0].id
    if mode != "sign_with":
        check(len(item.args) == 1 and mode in {
            "read", "write", "sign", "write_sign", "sign_again", "read_again", "authority",
            "signers", "read_all", "write_all"}, "invalid CPI account permission")
        return mode, name, None
    check(len(item.args) == 2 and isinstance(item.args[1], ast.List)
          and 2 <= len(item.args[1].elts) <= 16, "expected fixed signer seeds and bump")
    seeds = item.args[1].elts
    for seed in seeds[:-1]:
        check((isinstance(seed, ast.Constant) and isinstance(seed.value, str)
               and 1 <= len(seed.value.encode()) <= 32)
              or (isinstance(seed, ast.Attribute) and isinstance(seed.value, ast.Name)
                  and seed.attr == "key"), "expected string or account key seed")
    last = seeds[-1]
    check(isinstance(last, ast.Call) and isinstance(last.func, ast.Name)
          and last.func.id == "explicit_bump" and len(last.args) == 1 and not last.keywords
          and isinstance(last.args[0], ast.Attribute) and isinstance(last.args[0].value, ast.Name),
          "expected explicit bump field")
    return mode, name, seeds


def register_role(used, name, mode, local_pda):
    """Track each fixed account once, retaining the last requested role."""
    if mode == "read_again":
        check(used.get(name) in ("read", "write", "sign", "write_sign"),
              "read_again requires an earlier fixed account")
    elif mode in ("sign_again", "sign_with"):
        check(local_pda and used.get(name) == "write",
              f"{mode} requires an earlier write of a local PDA")
    else:
        check(name not in used, "duplicate CPI account or target")
    used[name] = mode


def render_invocation(node):
    """Rootbit's token codec requires JSON quoting for signer seed literals."""
    text = ast.unparse(node)
    if "'" not in text and '"' not in text:
        return text
    import io
    import json
    import tokenize
    tokens = tokenize.generate_tokens(io.StringIO(text).readline)
    return tokenize.untokenize(
        token._replace(string=json.dumps(ast.literal_eval(token.string)))
        if token.type == tokenize.STRING else token for token in tokens)


def check_signers(used, tail):
    if "sign_with" in used.values():
        check(not tail and all(m in ("read", "write", "sign_with") for m in used.values())
              and list(used.values()).count("sign_with") == 1, "sign_with requires one fixed signer")
    check(not tail or "read_again" not in used.values(), "read_again requires fixed CPI roles")
    check(not tail or "sign_again" not in used.values(), "sign_again requires fixed CPI roles")


def invocation(node, line, roles, targets, pdas, lookup):
    check(
        isinstance(node, ast.Call) and len(node.args) == 3 and not node.keywords, "invalid invoke"
    )
    program, accounts, data = node.args
    from .owner_call import binding, prefix_words, validate_source
    bound = binding(program, accounts)
    if bound:
        validate_source(bound, roles, lookup)
    target = ast.unparse(program)
    check(
        (bound or target in targets) and isinstance(accounts, ast.List) and isinstance(data, ast.List),
        "invalid CPI target or arguments",
    )
    metas = []
    used = {}
    authority = tail = False
    for item in accounts.elts:
        mode, name, seeds = cpi_role(item)
        check(
            (name in roles or name in targets) and name != (bound[0] if bound else target),
            "invalid CPI account or target",
        )
        if name in targets:
            check(mode == "read", "callee can only be forwarded read-only")
            register_role(used, name, mode, False)
            metas.append((name, False, "none"))
            continue
        role = roles[name]
        if mode in ("read_all", "write_all", "signers"):
            expected = {"read_all": "readonly", "write_all": "writable", "signers": "signers"}[mode]
            check(role.remaining == expected and item is accounts.elts[-1], "invalid CPI tail")
            tail = mode
            metas.append((name, mode == "write_all", mode))
            continue
        check(not role.remaining, "invalid CPI account")
        local_pda = name in pdas and not pdas[name].external
        if seeds:
            check(name not in pdas and not role.signer and role.layout not in ("alias", "member", "fresh"),
                  "sign_with requires a plain non-signer account")
            for seed in seeds[:-1]:
                if isinstance(seed, ast.Attribute):
                    check(lookup(ast.unparse(seed)) == "pubkey", "expected account key seed")
            field = seeds[-1].args[0]
            owner = roles.get(field.value.id)
            check(owner and owner.owned and field.attr not in ("is_signer", "is_writable")
                  and lookup(ast.unparse(field)) == "u8", "expected owned u8 bump field")
        register_role(used, name, mode, local_pda or bool(seeds))
        writes = mode in ("write", "write_sign")
        signs = mode in ("sign", "write_sign", "sign_again")
        check(not writes or role.writable, "missing write privilege for " + name)
        origin = "none"
        if seeds:
            origin = "invoke_signed"
        if mode == "authority":
            check(not authority, "duplicate conditional authority")
            authority = True
            origin = "authority"
        if signs:
            if local_pda:
                origin = "pda"
            else:
                check(role.signer, "missing signer privilege for " + name)
                origin = "transaction"
        metas.append((name, writes, origin))
    check(not authority or tail == "signers", "authority needs a final signer list")
    check_signers(used, tail)
    payload = []
    for arg in data.elts:
        if isinstance(arg, ast.Call) and ast.unparse(arg.func) == "keccak256":
            check(not bound and len(arg.args)==1 and not arg.keywords and isinstance(arg.args[0],ast.List)
                  and 1 <= len(arg.args[0].elts) <= 16, "expected bounded hash fields")
            for item in arg.args[0].elts:
                check(isinstance(item,ast.Call) and not item.keywords and len(item.args)==1
                      and ast.unparse(item.func) in ("u8","u64","pubkey"),"bad hash field")
                kind, value = ast.unparse(item.func), item.args[0]
                if isinstance(value,ast.Constant):
                    check(kind!="pubkey" and type(value.value) is int
                          and 0 <= value.value < 1 << int(kind[1:]),"bad hash literal")
                else:
                    check(lookup(ast.unparse(value))==kind,"hash field type mismatch")
            payload.append(("pubkey",ast.unparse(arg)))
            continue
        words = prefix_words(arg)
        if words:
            check(bound and arg is data.elts[-1] and all(lookup(w.id) == "u64" for w in words),
                  "expected a trailing prefix_words of u64 names on an owner invocation")
            payload.append(("prefix_words", tuple(w.id for w in words)))
            continue
        check(
            isinstance(arg, ast.Call) and len(arg.args) == 1 and not arg.keywords,
            "bad CPI argument",
        )
        t = ast.unparse(arg.func)
        x = arg.args[0]
        check(t in ("u8", "u64", "pubkey"), "bad CPI payload type")
        if isinstance(x, ast.Constant):
            check(
                t != "pubkey" and type(x.value) is int and 0 <= x.value < 1 << int(t[1:]),
                "bad CPI literal",
            )
        else:
            check(lookup(ast.unparse(x)) == t, "expected exact-width CPI value")
        payload.append((t, ast.unparse(x)))
    return Invocation(target, tuple(metas), tuple(payload), line, node)
