"""Small reference semantics for checked entry declarations. No compiler imports."""

from dataclasses import dataclass
from itertools import product
from struct import pack


NAMES = ("wire8", "wire64", "wire_len", "key_word", "rent_minimum")
LIMIT = (1 << 64) - 1
INITIAL = pack("<QQ", 37, 19)
# Both gates also run on extreme inputs to expose competing arithmetic errors.
INPUTS = ((0, 0), (1, 0), (7, 0), (LIMIT // 3, 0), (LIMIT - 1, 0), (LIMIT, 0),
          (0, 1), (LIMIT, 1), (7, 2), (LIMIT, 2))
STEPS = (("+", 1), ("-", 2), ("*", 3))


@dataclass(frozen=True)
class Program:
    label: str
    name: str
    source: str
    start: int | None
    steps: tuple

    def expected(self, n, gate):
        """Evaluate mathematical integers, checking each intermediate in order."""
        if gate == 1:
            return 711, INITIAL
        value = n if self.start is None else self.start
        for operation, operand in self.steps:
            if operation == "+":
                value += operand
            elif operation == "-":
                value -= operand
            elif operation == "*":
                value *= operand
            else:
                raise ValueError(operation)
            if not 0 <= value <= LIMIT:
                return 11, INITIAL
        if gate == 2:
            return 712, INITIAL
        return None, pack("<QQ", 81, value)


BODY = """program journal
checked integers
{declarations}
input n:u64 gate:u8
account state signer mut owned marker:u64 total:u64
state.marker = 81
require gate != 1 else 711
{calculation}
require gate != 2 else 712
accept
"""


def programs():
    # A declaration is renamed consistently within its own program. The model
    # only sees numbers and operations, never the spelling of a declaration.
    for first, second in product(STEPS, repeat=2):
        a = "%s %d" % first
        b = "%s %d" % second
        for form in ("direct", "nested", "native"):
            label = f"{form} {a} then {b}"
            for name in ("adjust", *NAMES):
                prefix = "native " if form == "native" else ""
                functions = f"{prefix}fn {name}(k:u64) -> u64 = k {a}"
                if form == "nested":
                    functions += f"\nfn apply(k:u64) -> u64 = {name}(k) {b}"
                    call = "state.total = apply(n)"
                else:
                    call = f"let delta = {name}(n)\nstate.total = delta {b}"
                source = BODY.format(declarations=functions, calculation=call)
                yield Program(label, name, source, None, (first, second))

    for nested in (False, True):
        for name in ("sample", "wire_len"):
            functions = f"fn {name}() -> u8 = 7"
            if nested:
                functions += f"\nfn size() -> u8 = {name}()"
            call = "size" if nested else name
            source = BODY.format(declarations=functions,
                                 calculation=f"let delta = {call}()\nstate.total = u64(delta)")
            yield Program("narrow nested" if nested else "narrow direct", name, source, 7, ())

    for name in ("Credit", *NAMES):
        source = BODY.format(declarations=f"struct {name} amount:u64",
                             calculation=f"let entry = {name}(n)\nstate.total = entry.amount - 2")
        yield Program("constructor", name, source, None, (("-", 2),))

    # Only the qualified method is renamed. The entry read still denotes
    # the length of a u64 and a u8 on the wire, independent of the source.
    for name in ("amount", "wire_len"):
        source = BODY.format(
            declarations=f"struct Cell value:u64\nfn Cell.{name}(self) -> u64 = self.value",
            calculation=f"let cell = Cell(n)\nstate.total = cell.{name}() + wire_len()")
        yield Program("qualified", name, source, None, (("+", 9),))
