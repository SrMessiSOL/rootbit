"""Port of solana-developers/program-examples basics/counter, with client-side creation."""
from hashlib import sha256

from .actions import Access, Action, Function, Param, Role, Struct, analyze
from .native import compile_layouts
from .wire import Layout


def discriminator(name):
    return sha256(name.encode()).digest()[:8]


Counter = Struct("Counter", (("marker", "u64"), ("count", "u64")))
marker = int.from_bytes(discriminator("account:Counter"), "little")
inc = Function("inc", (Param("value", "u64"),), "u64", "value + 1")

actions = (
    Action("initialize_counter", 1, (Role("counter", Access.WRITE, True, Counter),), (), f"""
        require counter.marker == 0 else 3000
        require counter.count == 0 else 3000
        counter.marker = {marker}"""),
    Action("increment", 2, (Role("counter", Access.WRITE, False, Counter),), (), f"""
        require counter.marker == {marker} else 3002
        let updated: u64 = inc(counter.count)
        counter.count = updated""", (inc,)),
)


def program(optimize=True):
    layouts = tuple(Layout(op, discriminator=discriminator("global:" + op.name))
                    for op in analyze(actions))
    return compile_layouts(layouts, optimize)
