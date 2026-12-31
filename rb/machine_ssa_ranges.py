"""Unsigned intervals on cyclic machine SSA, without unrolling.

None is bottom during iteration. An input or an opaque result has the
entire word range. Never act on an intermediate or incomplete solution.
"""
from .machine_ssa import OutsideSubset, functions
from .sbpf import ALU, FP, LOAD, STORE

MAX = (1 << 64) - 1
TOP = (0, MAX)
WIDTHS = {op: width for width, op in LOAD.items()}


def identity_limit(op, imm):
    """Largest unsigned input bound proving an immediate identity."""
    if 0 < imm < 1 << 31:
        if op == ALU["&"] and imm & (imm + 1) == 0:
            return imm
        if op == ALU["%"]:
            return imm - 1
    return None


def _hull(values):
    lo, hi = MAX, -1
    for interval in values:
        if interval is not None:
            lo, hi = min(lo, interval[0]), max(hi, interval[1])
    return None if hi < 0 else (lo, hi)


def _constant(n):
    return n & MAX, n & MAX


def _transfer(code, pc, loc, args, summaries):
    op, pair, _, imm = code[pc]
    signed = ((imm & 0xffffffff) ^ (1 << 31)) - (1 << 31)
    if op == 0x85:
        return summaries[pc + 1 + imm].get(loc, TOP)
    if op in (0xb7, 0x7a):
        return _constant(signed)
    if op == 0x18:
        return _constant((code[pc + 1][3] << 32) | (imm & 0xffffffff))
    if op in WIDTHS and pair >> 4 != FP:
        return 0, (1 << (8 * WIDTHS[op])) - 1
    if any(value is None for value in args):
        return None
    if op in (0xbf, LOAD[8], STORE[8]):
        return args[0]
    a, b = args[0]
    if op == 0xbc:
        return args[0] if b <= 0xffffffff else (0, 0xffffffff)
    if op == 0x77:
        return a >> imm, b >> imm
    if op == 0x67:
        return (a << imm, b << imm) if b <= MAX >> imm else TOP
    x, y = args[1] if op & 8 else _constant(signed)
    base = op & ~8
    if base == ALU["+"] and b + y <= MAX:
        return a + x, b + y
    if base == ALU["-"] and a >= y:
        return a - y, b - x
    if base == ALU["*"] and b * y <= MAX:
        return a * x, b * y
    if base == ALU["/"] and x:
        return a // y, b // x
    if base == ALU["%"] and x:
        return 0, min(b, y - 1)
    if base == ALU["&"]:
        return 0, min(b, y)
    return TOP


def intervals(code, graph, summaries=None):
    """Return ranges at reads, including all live arms of each phi.

    Only trust direct frame facts while no indirect store could have
    changed a frame word. See the caller-side write barrier below.
    """
    values = {}
    steps = 1_000_000
    callees = {} if summaries is None else summaries

    def read(version):
        return TOP if version[0] == "input" else values.get(version)

    def assign(version, interval):
        previous = read(version)
        combined = _hull((previous, interval))
        if previous == combined:
            return False
        # Increasing loop counters otherwise grow one trip at a time.
        # Widen only growing phis and still require a complete stable pass.
        if iteration >= 6 and previous is not None and version[0] == "phi":
            combined = TOP
        values[version] = combined
        return True

    for iteration in range(16):
        changed = False
        for (pc, loc), arms in graph.phis.items():
            changed |= assign(("phi", pc, loc), _hull(read(v) for v in arms.values()))
        for pc, writes in graph.writes.items():
            for loc, version in writes.items():
                operands = [read(v) for v in graph.dependencies[version]]
                changed |= assign(version, _transfer(code, pc, loc, operands, callees))
        steps -= len(graph.reads) + len(graph.phis)
        if steps < 0:
            break
        if not changed:
            result = {pc: {loc: read(v) for loc, v in uses.items()}
                      for pc, uses in graph.reads.items()}
            if any(None in row.values() for row in result.values()):
                raise OutsideSubset("unresolved SSA fact")
            return result
    raise OutsideSubset("SSA interval fixed point exceeded budget")


def linked_intervals(code, *, latches=None):
    """Summarize scalar returns in reverse call order for fixed ABI code.

    Assumes the typed VM layout with non-frame account writes. Every
    caller argument starts unknown at callee entry. Summaries include
    error returns and are not edits to the already-linked instructions.
    """
    graphs = functions(code, latches=latches)
    summaries, observations = {}, {}
    for start, graph in graphs.items():
        uses = intervals(code, graph, summaries)
        observations.update(uses)
        if start:
            exits = [row for pc, row in uses.items() if code[pc][0] == 0x95]
            summaries[start] = {reg: _hull(row[reg] for row in exits) for reg in range(6)}
    return graphs, observations, summaries
