"""Experimental operation schemas. ABI and native code share resolved operations."""
from dataclasses import dataclass
from enum import Enum
import re
import struct

from rb import ir, sbpf
from rb.compiler import Compiler
from rb.language import Program
from .semantic import resolve, width
from .native import Native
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


def analyze(actions):
    names(actions)
    if not actions or len({a.tag for a in actions}) != len(actions):
        raise ValueError("empty or duplicate dispatch")
    for a in actions:
        names((*a.roles, *a.params))
        if not a.roles or type(a.tag) is not int or not 0 <= a.tag <= 255:
            raise ValueError("invalid roles or tag")
        for role in a.roles:
            if not isinstance(role.access, Access) or type(role.signer) is not bool:
                raise ValueError("invalid role")
    return tuple(resolve(a) for a in actions)


def layout(program, prefix=False):
    # Use existing loader checks. Byte slots express exact packed widths;
    # typed field names and offsets live only in the resolved operation.
    def raw(n):
        q, r = divmod(n, 8)
        return " ".join([f"word{i}:u64" for i in range(q)] + [f"byte{i}:u8" for i in range(r)])

    lines = ["program envelope"]
    for i, role in enumerate(program.roles):
        if prefix:
            lines.append(f"account slot{i}")
            continue
        flags = (" signer" if role.signer else "") + (" mut" if role.access == Access.WRITE else "")
        size = sum(width(f.kind) for f in program.fields if f.owner == role.name)
        if size:
            flags += " owned " + raw(size)
        lines.append(f"account {role.name}" + flags)
    lines.extend(["input " + raw(program.size), "accept"])
    return Program(ir.encode("\n".join(lines) + "\n"))


def describe_resolved(programs):
    ops = []
    for a in programs:
        params = [dict(name=f.name, kind=f.kind, offset=f.offset) for f in a.inputs]
        roles = []
        for r in a.roles:
            members = [dict(name=f.name, kind=f.kind, offset=f.offset - 88)
                       for f in a.fields if f.owner == r.name]
            roles.append(dict(name=r.name, access=r.access, signer=r.signer, fields=members))
        ops.append(dict(name=a.name, tag=a.tag, accounts=roles, inputs=params, size=a.size))
    return dict(format="rootbit-actions-experimental-2", operations=ops)


def describe(actions):
    return describe_resolved(analyze(actions))


class Router(Compiler):
    retry_length = None

    def error(self, code):
        # parse_input uses 8 for instruction length. Only the read-only
        # prefix can retry another declared size. All other errors exit.
        if self.retry_length is not None and code == 8:
            return self.retry_length
        return super().error(code)


def build(actions, optimize=True):
    """Route by account count then opcode. Each fragment checks its own ABI again."""
    actions = analyze(actions)
    abi = describe_resolved(actions)
    groups = {}
    for a, desc in zip(actions, abi["operations"]):
        groups.setdefault(len(a.roles), {}).setdefault(desc["size"], []).append(a)

    router = Router(layout(actions[0], True), False)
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
            router.p = layout(group[0], True)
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
        code = Native(layout(a), optimize).start(a)
        # Copy whole linked fragments. Internal relative branches stay local.
        for op, regs, off, imm in struct.iter_unpack("<BBhI", code):
            router.emit(op, regs & 15, regs >> 4, off, imm)
    code, _ = router.link()
    return sbpf.elf(code), abi
