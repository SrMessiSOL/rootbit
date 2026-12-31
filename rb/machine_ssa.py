"""Pruned SSA over forward sBPF instruction slots, before or after linking.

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


def _flow(code):
    _require(code, "empty instruction stream")
    parents, effects, successors = {0: set()}, {}, {}
    for pc, row in enumerate(code):
        if pc not in parents:
            continue
        op, _, off, _ = row
        _require(op, "reachable continuation")
        if op == 0x18:
            _require(pc + 1 < len(code) and code[pc + 1][:3] == (0, 0, 0),
                     "invalid wide immediate continuation")
        effects[pc] = _effect(*row)
        targets = set()
        if op not in (5, 0x95):
            targets.add(pc + (2 if op == 0x18 else 1))
        if op == 5 or op & ~8 in JUMPS.values():
            targets.add(pc + 1 + off)
        for target in targets:
            _require(pc < target < len(code), "expected forward control flow")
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


def analyze(code):
    """Decoded (opcode, register pair, offset, immediate) tuples, entry at 0."""
    parents, effects, successors = _flow(code)
    # Effects were inserted in slot order. The order of discovery in parents
    # can differ because a branch can discover its target before fallthrough.
    live = {}
    budget = 1_000_000
    for pc in reversed(effects):
        reads, writes, _ = effects[pc]
        needed = set().union(*(live[t] for t in successors[pc]))
        live[pc] = needed.difference(writes).union(reads)
        budget -= len(live[pc])
        _require(budget >= 0, "SSA live-set budget exceeded")
    _require(all(loc >= 0 for loc in live[0]), "uninitialized frame word on an incoming edge")

    graph = Graph(parents, {}, {}, {}, {}, set(), {})
    outgoing = {}
    remaining = {pc: len(edges) for pc, edges in successors.items()}
    for pc, (reads, writes, operands) in effects.items():
        preds = sorted(parents[pc])
        state = {}
        if not preds:
            state = {reg: ("input", -1, reg) for reg in live[pc]}
        else:
            # In a DAG the common dominator of all predecessors is the idom.
            common = preds[0]
            for parent in preds[1:]:
                while parent != common:
                    if parent > common:
                        parent = graph.idom[parent]
                    else:
                        common = graph.idom[common]
            graph.idom[pc] = common
            for loc in live.pop(pc):
                first = outgoing[preds[0]][loc]
                if all(outgoing[p][loc] == first for p in preds[1:]):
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
    return graph


def before_link(c):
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
        return analyze(code)
    except OutsideSubset:
        return None
