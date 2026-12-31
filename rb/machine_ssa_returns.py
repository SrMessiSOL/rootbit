"""Use scalar return intervals while branches are still symbolic."""
from .machine_ssa import OutsideSubset
from .machine_ssa_ranges import identity_limit, linked_intervals
from .registers import protected
from .sbpf import FP, JUMPS, LOAD, STORE
from .schedule import compact


def _resolve(c):
    """Check every provisional call displacement against the emitter's map."""
    entries = {section.removeprefix("native "): pc for section, pc in c.sections
               if section.startswith("native ")}
    if entries.keys() != c.leaves.keys() or len(set(entries.values())) != len(entries):
        raise OutsideSubset("missing native section")
    sites = {}
    for name, pcs in c.leaves.items():
        if not name.startswith("__rbi_leaf_") or not pcs:
            raise OutsideSubset("expected a scalar function")
        for pc in pcs:
            if pc in sites:
                raise OutsideSubset("duplicate local call")
            sites[pc] = entries[name]

    code = []
    for pc, (op, d, s, off, imm, _) in enumerate(c.insns):
        if op == 0x85:
            if (d, s, off) != (0, 1, 0) or sites.pop(pc, None) != pc + 1 + imm:
                raise OutsideSubset("unknown call or mismatched target")
        if op == 5 or op & ~8 in JUMPS.values():
            if not isinstance(off, str) or off not in c.labels:
                raise OutsideSubset("expected a symbolic branch")
            off = c.labels[off] - pc - 1
        elif isinstance(off, str):
            raise OutsideSubset("unknown relocation")
        code.append((op, d | (s << 4), off, imm))
    if sites:
        raise OutsideSubset("missing local call")
    return code


def _safe_reloads(code, graph):
    """Frame words definitely assigned since the last indirect store.

    Each bit represents one direct aligned eight-byte word. Calls here
    are already checked to use private frames without external writes.
    """
    full = (1 << (4096 // 8)) - 1
    out = {}
    for _ in range(16):
        changed = False
        safe = set()
        for pc in graph.reads:
            parents = graph.parents[pc]
            incoming = full if parents else 0
            for parent in parents:
                incoming &= out.get(parent, full)
            op, pair, off, _ = code[pc]
            if op in (*STORE.values(), 0x7a):
                if pair & 15 == FP:
                    incoming |= 1 << (-off // 8 - 1)
                else:
                    incoming = 0
            if op == LOAD[8] and pair >> 4 == FP and incoming & (1 << (-off // 8 - 1)):
                safe.add(pc)
            if out.get(pc) != incoming:
                out[pc] = incoming
                changed = True
        if not changed:
            return safe
    return set()  # Never act on an incomplete loop solution.


def _return_versions(code, graph):
    """Versions originating only in scalar r2 results, including phi cycles."""
    safe = _safe_reloads(code, graph)
    users = {}
    calls, other = set(), set()
    for version, args in graph.dependencies.items():
        kind, pc, loc = version
        if kind == "write":
            op = code[pc][0]
            if op == 0x85 and loc == 2:
                calls.add(version)
                continue
            if not (op == 0xbf or op == STORE[8] and loc < 0 or pc in safe):
                other.add(version)
                continue
        for arg in args:
            if arg[0] == "input":
                other.add(arg)
            users.setdefault(arg, []).append(version)

    def reachable(seeds):
        seen = set(seeds)
        pending = list(seen)
        while pending:
            for version in users.get(pending.pop(), ()):
                if version not in seen:
                    seen.add(version)
                    pending.append(version)
        return seen

    # Require a real source, and veto the entire join if any incoming
    # definition was opaque. Neither traversal depends on phi order.
    return reachable(calls) - reachable(other)


def simplify_returns(c):
    """Remove proven immediate identities on returned scalar words."""
    if (not c.optimize or not c.typed_integers or c.verify_all or c.outlining
            or c.store_bounds or c.fixed_store_checks or c.expired_loop_slots
            or getattr(c, "ratios", None)):
        return
    blocked = (protected(c) | set(c.labels.values()) | set(c.repeat_bounds)
               | {pc for _, pc in c.sections})
    limits = {}
    for pc, (op, d, s, off, imm, _) in enumerate(c.insns):
        if 2 <= d < FP and not s and not off and pc not in blocked:
            limit = identity_limit(op, imm)
            if limit is not None:
                limits[pc] = d, limit
    if not limits:
        return
    try:
        code = _resolve(c)
        graphs, facts, _ = linked_intervals(code, latches=c.repeat_bounds)
    except OutsideSubset:
        return

    erase = set()
    for graph in graphs.values():
        candidates = limits.keys() & graph.reads.keys()
        if not candidates:
            continue
        returned = _return_versions(code, graph)
        for pc in candidates:
            dst, limit = limits[pc]
            if graph.reads[pc][dst] in returned and facts[pc][dst][1] <= limit:
                erase.add(pc)
    if not erase:
        return

    # compact relocates sections, labels and latches. Native calls are
    # already PC-relative, so relocate BOTH ends of every edge as a batch.
    positions = compact(c, erase)
    for sites in c.leaves.values():
        for i, pc in enumerate(sites):
            new_pc = positions[pc]
            op, d, s, off, imm, text = c.insns[new_pc]
            delta = positions[pc + 1 + imm] - new_pc - 1
            c.insns[new_pc] = op, d, s, off, delta, text
            sites[i] = new_pc
