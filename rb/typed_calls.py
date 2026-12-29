"""Source-level contracts for checked expression calls, independent of layout."""

from dataclasses import dataclass
import ast
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .semantics import Analysis


@dataclass(frozen=True)
class Signature:
    owner: str | None
    name: str
    parameters: tuple[tuple[str, str], ...]
    result: str
    line: int

    def resolve(self, node, expected, receiver, line):
        if (
            node.keywords
            or len(node.args) != len(self.parameters)
            or expected not in (None, self.result)
            or (receiver is None) != (self.owner is None)
        ):
            raise ValueError(
                f"function signature mismatch for {self.name} defined at line {self.line}"
            )
        return Call(self, receiver, line, tuple(node.args))


@dataclass(frozen=True)
class Call:
    signature: Signature
    receiver: str | None
    line: int
    operands: tuple[ast.expr, ...]

    def arguments(self):
        for (name, kind), operand in zip(self.signature.parameters, self.operands, strict=True):
            yield name, kind, operand


@dataclass(frozen=True)
class Definition:
    signature: Signature
    body: ast.expr


@dataclass(frozen=True)
class CheckedProgram:
    signatures: tuple[Signature, ...]
    calls: tuple[Call, ...]
    expanded_lines: bool
    analysis: 'Analysis'
    # Physical rows through the last leading source guard, before frontend
    # expansion. This evidence is local to lowering and never enters the ABI.
    guard_prefix: tuple[str, ...] = ()
