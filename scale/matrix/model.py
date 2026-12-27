"""Observable contracts for the single-account lane of the program matrix."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    label: str
    data: bytes
    before: bytes
    after: bytes
    error: int | None = None


@dataclass(frozen=True)
class Program:
    number: int
    name: str
    path: str
    scope: str
    cases: tuple[Case, ...]
    source: str = ""
