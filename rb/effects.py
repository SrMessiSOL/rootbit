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


def invocation(node, line, roles, targets, pdas, lookup):
    check(
        isinstance(node, ast.Call) and len(node.args) == 3 and not node.keywords, "invalid invoke"
    )
    program, accounts, data = node.args
    target = ast.unparse(program)
    check(
        target in targets and isinstance(accounts, ast.List) and isinstance(data, ast.List),
        "invalid CPI target or arguments",
    )
    metas = []
    used = set()
    authority = tail = False
    for item in accounts.elts:
        check(
            isinstance(item, ast.Call) and len(item.args) == 1 and not item.keywords, "bad CPI role"
        )
        mode = ast.unparse(item.func)
        name = ast.unparse(item.args[0])
        check(
            (name in roles or name in targets) and name not in used and name != target,
            "invalid CPI account or target",
        )
        if name in targets:
            check(mode == "read", "callee can only be forwarded read-only")
            used.add(name)
            metas.append((name, False, "none"))
            continue
        role = roles[name]
        if mode in ("read_all", "write_all", "signers"):
            expected = {"read_all": "readonly", "write_all": "writable", "signers": "signers"}[mode]
            check(role.remaining == expected and item is accounts.elts[-1], "invalid CPI tail")
            tail = mode
            metas.append((name, mode == "write_all", mode))
            continue
        check(
            not role.remaining and mode in ("read", "write", "sign", "write_sign", "authority"),
            "invalid CPI account",
        )
        used.add(name)
        writes = mode in ("write", "write_sign")
        signs = mode in ("sign", "write_sign")
        check(not writes or role.writable, "missing write privilege for " + name)
        origin = "none"
        if mode == "authority":
            check(not authority, "duplicate conditional authority")
            authority = True
            origin = "authority"
        if signs:
            if name in pdas and not pdas[name].external:
                origin = "pda"
            else:
                check(role.signer, "missing signer privilege for " + name)
                origin = "transaction"
        metas.append((name, writes, origin))
    check(not authority or tail == "signers", "authority needs a final signer list")
    payload = []
    for arg in data.elts:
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
