"""Experimental operation schemas. ABI and native code share resolved operations."""
from dataclasses import dataclass
from enum import Enum
import re

from .semantic import resolve
from .wire import Layout
from .native import compile_layouts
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


def describe_layouts(layouts):
    return dict(format="rootbit-actions-experimental-2",
                operations=[layout.describe() for layout in layouts])


def describe(actions):
    return describe_layouts(map(Layout, analyze(actions)))


def build(actions, optimize=True):
    layouts = tuple(map(Layout, analyze(actions)))
    return compile_layouts(layouts, optimize), describe_layouts(layouts)
