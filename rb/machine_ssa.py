"""Pruned SSA over sBPF instruction slots, before or after linking.

Track register versions and direct, aligned frame words. The frame pointer
cannot escape. A load from external memory produces a fresh value. No
equality of values, independence of accounts or branch feasibility follows
from a def-use edge. Arithmetic and traps are checked separately.
"""
from dataclasses import dataclass

from .sbpf import ALU, FP, JUMPS, LOAD, STORE


class OutsideSubset(ValueError):
    """The optional pre-link analysis cannot represent this instruction stream."""


def _require(ok, message):
    if not ok:
        raise OutsideSubset(message)


def _frame(off, wide):
    _require(wide and -4096 <= off < 0 and off % 8 == 0, "expected aligned frame word")
    return off


def _effect(op, pair, off, imm):
    """Scalar reads (including addresses), writes, and value operands."""
    d, s = pair & 15, pair >> 4
    _require(0 <= s <= FP and d <= FP, "invalid register")
    if op == 0x95:
        return (0,), (), ()
    if op == 5:
        return (), (), ()
    if op in (*STORE.values(), 0x7a):
        data = () if op == 0x7a else (s,)
        _require(FP not in data, "frame pointer escape")
        written = (_frame(off, op in (STORE[8], 0x7a)),) if d == FP else ()
        return (d, *data), written, data
    _require(d != FP, "unexpected frame pointer operand")
    if op in LOAD.values():
        data = (_frame(off, op == LOAD[8]),) if s == FP else ()
        return (s, *data), (d,), data
    if op in (0xb7, 0x18):
        _require(not s and not off, "invalid immediate")
        return (), (d,), ()
    if op in (0xbf, 0xbc):
        _require(s != FP and not off and not imm and (op != 0xbc or d == s),
                 "unsupported move or frame pointer escape")
        return (s,), (d,), (s,)
    if op in (0x67, 0x77):
        _require(not s and not off and 0 <= imm < 64, "invalid shift")
        return (d,), (d,), (d,)
    operands = (d, s) if op & 8 else (d,)
    _require(FP not in operands, "frame pointer escape")
    if op & ~8 in JUMPS.values():
        return operands, (), ()
    if op & ~8 in ALU.values() and not off:
        return operands, (d,), operands
    raise OutsideSubset(f"unsupported instruction {op:#x}")


def _flow(code, latches, start, stop, linked):
    _require(code, "empty instruction stream")
    parents, effects, successors = {start: set()}, {}, {}
    for pc in range(start, stop):
        row = code[pc]
        if pc not in parents:
            continue
        op, _, off, _ = row
        _require(op, "reachable continuation")
        if op == 0x18:
            _require(pc + 1 < stop and code[pc + 1][:3] == (0, 0, 0),
                     "invalid wide immediate continuation")
        if linked and op == 0x85:
            _require(row[1:3] == (0x10, 0), "expected a direct local call")
            # The callee has a private frame. Conservatively account for
            # every incoming register and fresh caller-saved results.
            effects[pc] = tuple(range(10)), tuple(range(6)), tuple(range(10))
        elif linked and start and op == 0x95:
            effects[pc] = tuple(range(6)), (), ()
        else:
            effects[pc] = _effect(*row)
        targets = set()
        if op not in (5, 0x95):
            targets.add(pc + (2 if op == 0x18 else 1))
        if op == 5 or op & ~8 in JUMPS.values():
            targets.add(pc + 1 + off)
        for target in targets:
            if target <= pc:
                bound = latches.get(pc)
                _require(start < target < pc and target in parents and type(bound) is int
                         and 0 < bound <= 65535, "expected forward control flow or declared latch")
            _require(start <= target < stop, "unexpected control flow across function boundary")
            parents.setdefault(target, set()).add(pc)
        successors[pc] = targets
    return parents, effects, successors


@dataclass
class Graph:
    parents: dict
    idom: dict
    reads: dict
    writes: dict
    phis: dict
    used: set
    dependencies: dict

    def dominates(self, ancestor, pc):
        if ancestor not in self.parents or pc not in self.parents:
            return False
        while pc > ancestor:
            pc = self.idom[pc]
        return pc == ancestor

    def origins(self, pc):
        """Return the phis in the backward value slice of this instruction."""
        pending, seen, result = list(self.reads[pc].values()), set(), set()
        while pending:
            version = pending.pop()
            if version in seen:
                continue
            seen.add(version)
            kind, at, loc = version
            if kind == "phi":
                result.add((at, loc))
            pending.extend(self.dependencies.get(version, ()))
        return result


def analyze(code, *, latches=None):
    """Decode register and frame SSA, allowing only declared natural loops."""
    return _region(code, latches or {}, 0, len(code), False)


def _region(code, latches, start, stop, linked):
    parents, effects, successors = _flow(code, latches, start, stop, linked)
    # Liveness is a least fixed point. Never cut off an incoming path after
    # a number of trips. A declared latch authorizes a cycle, not a proof of
    # its trip count. A resource limit rejects the complete analysis.
    live = {pc: set() for pc in effects}
    budget = 1_000_000
    changed = True
    while changed:
        changed = False
        for pc in reversed(effects):
            reads, writes, _ = effects[pc]
            needed = set().union(*(live[t] for t in successors[pc]))
            here = needed.difference(writes).union(reads)
            budget -= len(here) + 1
            _require(budget >= 0, "SSA live-set budget exceeded")
            if here != live[pc]:
                live[pc] = here
                changed = changed or any(parent >= pc for parent in parents[pc])
    _require(all(loc >= 0 for loc in live[start]), "uninitialized frame word on an incoming edge")

    graph = Graph(parents, {}, {}, {}, {}, set(), {})
    outgoing = {}
    remaining = {pc: len(edges) for pc, edges in successors.items()}
    headers = set()
    for pc, (reads, writes, operands) in effects.items():
        preds = sorted(p for p in parents[pc] if p < pc)
        state = {}
        if not preds:
            state = {reg: ("input", -1, reg) for reg in live[pc]}
        else:
            # Compute idom without backedges. Validate below that each such
            # edge returns to a dominator, so omitting it here was legal.
            common = preds[0]
            for parent in preds[1:]:
                while parent != common:
                    if parent > common:
                        parent = graph.idom[parent]
                    else:
                        common = graph.idom[common]
            graph.idom[pc] = common
            if len(preds) != len(parents[pc]):
                headers.add(pc)
            for loc in live[pc]:
                first = outgoing[preds[0]][loc]
                if pc not in headers and all(outgoing[p][loc] == first for p in preds[1:]):
                    state[loc] = first
                else:
                    args = {p: outgoing[p][loc] for p in preds}
                    graph.phis[pc, loc] = args
                    state[loc] = version = ("phi", pc, loc)
                    graph.dependencies[version] = tuple(args.values())
                    graph.used.update(args.values())
            for parent in preds:
                remaining[parent] -= 1
                if not remaining[parent]:
                    del outgoing[parent]
        graph.reads[pc] = {loc: state[loc] for loc in reads}
        graph.used.update(graph.reads[pc].values())
        graph.writes[pc] = {loc: ("write", pc, loc) for loc in writes}
        for version in graph.writes[pc].values():
            graph.dependencies[version] = tuple(state[loc] for loc in operands)
        state.update(graph.writes[pc])
        if successors[pc]:
            outgoing[pc] = state
    for header in headers:
        for parent in parents[header]:
            if parent < header:
                continue
            _require(graph.dominates(header, parent), "irreducible backedge")
            for loc in live[header]:
                arg = outgoing[parent][loc]
                graph.phis[header, loc][parent] = arg
                graph.dependencies["phi", header, loc] += (arg,)
                graph.used.add(arg)
    return graph


def functions(code, *, latches=None):
    """Linked, contiguous functions with actual forward call offsets.

    Return per-entry SSA graphs. Reject recursion, cross-function jumps
    and callees writing through anything other than their private frame.
    """
    targets = {0}
    for pc, (op, pair, off, delta) in enumerate(code):
        if op == 0x85:
            target = pc + 1 + delta
            _require(pair == 0x10 and off == 0 and pc < target < len(code)
                     and code[target][0] != 0, "expected forward local call")
            targets.add(target)
    starts = sorted(targets)
    result, depths = {}, {}
    for start, stop in reversed(list(zip(starts, starts[1:] + [len(code)]))):
        graph = _region(code, latches or {}, start, stop, True)
        depths[start] = 0
        returns = False
        for pc in graph.reads:
            op, pair, _, delta = code[pc]
            if op == 0x85:
                target = pc + 1 + delta
                depths[start] = max(depths[start], 1 + depths[target])
                _require(depths[start] <= 8, "local call depth exceeds eight")
            if start and op in (*STORE.values(), 0x7a):
                _require(pair & 15 == FP, "external write in scalar callee")
            returns |= op == 0x95
        _require(returns, "missing return")
        result[start] = graph
    return result


def before_link(c, *, with_code=False):
    """Resolve symbolic branches on a copy. Return None outside the subset.

    In the unlinked body all failure and implicit success exits overwrite
    r0 then exit. Their status values don't matter to a register use check.
    """
    code = []
    end = len(c.insns)
    errors = set(c.failures.values())
    for pc, (op, d, s, off, imm, _) in enumerate(c.insns):
        if op == 5 or op & ~8 in JUMPS.values():
            target = end if off in errors else c.labels.get(off)
            if target is None or not 0 <= target <= end:
                return None
            off = target - pc - 1
        code.append((op, d | (s << 4), off, imm))
    code.extend([(0xb7, 0, 0, 0), (0x95, 0, 0, 0)])
    try:
        graph = analyze(code, latches=c.repeat_bounds)
        return (code, graph) if with_code else graph
    except OutsideSubset:
        return None
