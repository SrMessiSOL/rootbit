"""Experimental operation schemas. Bodies use existing trusted Rootbit source."""
from dataclasses import dataclass, asdict
from enum import Enum
import re
import struct

from rb import ir, sbpf
from rb.compiler import Compiler
from rb.language import Program
from .adapter import fields
from .integers import TYPES


class Access(str, Enum):
    READ = "read"
    WRITE = "write"


@dataclass(frozen=True)
class Role:
    name: str
    access: Access = Access.READ
    signer: bool = False
    layout: str = ""


@dataclass(frozen=True)
class Param:
    name: str
    kind: str

    def __post_init__(self):
        if self.kind not in TYPES:
            raise ValueError("unknown integer type")


@dataclass(frozen=True)
class Action:
    name: str
    tag: int
    roles: tuple[Role, ...]
    params: tuple[Param, ...]
    body: str


def names(items):
    result = [x.name for x in items]
    if len(set(result)) != len(items) or any(not re.fullmatch("[a-z][a-z0-9_]*", n) for n in result):
        raise ValueError("invalid or duplicate name")


def lower(action):
    names((*action.roles, *action.params))
    if not action.roles or type(action.tag) is not int or not 0 <= action.tag <= 255:
        raise ValueError("invalid roles or tag")
    declarations = ["program " + action.name]
    for role in action.roles:
        if not isinstance(role.access, Access) or type(role.signer) is not bool or "\n" in role.layout:
            raise ValueError("invalid role")
        flags = (" signer" if role.signer else "") + (" mut" if role.access == Access.WRITE else "")
        if role.layout:
            flags += " owned " + role.layout
        declarations.append("account " + role.name + flags)
    wire = []
    for p in action.params:
        parts = fields(p.name, p.kind)
        wire += [(p.name, p.kind)] if p.kind in ("u8", "u64") else parts
    declarations.append("input action:u8" + "".join(f" {n}:{k}" for n, k in wire))
    declarations += [f"require action == {action.tag} else 211", action.body.strip(), "accept"]
    program = Program(ir.encode("\n".join(declarations) + "\n"))
    expected = 1 + sum(TYPES[p.kind].bits // 8 for p in action.params)
    if program.input_size != expected or list(program.accounts) != [r.name for r in action.roles]:
        raise ValueError("unexpected lowered layout")
    for r, a in zip(action.roles, program.accounts.values()):
        if ("signer" in a.flags) != r.signer or ("mut" in a.flags) != (r.access == Access.WRITE):
            raise ValueError("permission drift")
    return program


def describe(actions):
    names(actions)
    if not actions or len({a.tag for a in actions}) != len(actions):
        raise ValueError("empty or duplicate dispatch")
    ops = []
    for a in actions:
        p = lower(a)
        offset = 1
        params = []
        for param in a.params:
            params.append(dict(**asdict(param), offset=offset))
            offset += TYPES[param.kind].bits // 8
        ops.append(dict(name=a.name, tag=a.tag, accounts=[asdict(r) for r in a.roles],
                        inputs=params, size=offset))
    return dict(format="rootbit-actions-experimental-1", operations=ops)


class Router(Compiler):
    retry_length = None

    def error(self, code):
        # parse_input uses 8 for instruction length. Only the read-only
        # prefix can retry another declared size. All other errors exit.
        if self.retry_length is not None and code == 8:
            return self.retry_length
        return super().error(code)


class Fragment(Compiler):
    def link(self):
        self.code, listing = super().link()
        return self.code, listing


def build(actions, optimize=True):
    """Route by account count then opcode. Each fragment checks its own ABI again."""
    abi = describe(actions)
    groups = {}
    for a, desc in zip(actions, abi["operations"]):
        groups.setdefault(len(a.roles), {}).setdefault(desc["size"], []).append(a)

    def prefix(a):
        # The loader accepts variable-size accounts. The prefix reads no account data.
        generic = tuple(Role(f"slot{i}") for i in range(len(a.roles)))
        return lower(Action("router", a.tag, generic, a.params, "require action <= 255"))

    router = Router(prefix(actions[0]), False)
    saved = router.reserve(8)
    router.store(sbpf.FP, saved, 1)
    router.load(2, 1)
    for n in groups:
        router.branch("==", 2, n, f"count{n}")
    router.finish(1)
    for n, by_size in groups.items():
        router.mark(f"count{n}")
        for i, group in enumerate(by_size.values()):
            router.load(1, sbpf.FP, saved)
            router.p = prefix(group[0])
            if i + 1 < len(by_size):
                router.retry_length = router.label()
            router.parse_input()
            router.load(2, sbpf.FP, router.in_data)
            router.load(2, 2, 0, 1)
            router.load(1, sbpf.FP, saved)
            for a in group:
                router.branch("==", 2, a.tag, f"action{a.tag}")
            router.finish(211)
            if router.retry_length is not None:
                router.mark(router.retry_length)
                router.retry_length = None
    for a in actions:
        router.mark(f"action{a.tag}")
        fragment = Fragment(lower(a), optimize)
        fragment.build()
        # Copy whole linked fragments. Internal relative branches stay local.
        for op, regs, off, imm in struct.iter_unpack("<BBhI", fragment.code):
            router.emit(op, regs & 15, regs >> 4, off, imm)
    code, _ = router.link()
    return sbpf.elf(code), abi
