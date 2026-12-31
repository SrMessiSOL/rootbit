"""Use scalar return intervals while branches are still symbolic."""
from .machine_ssa import OutsideSubset
from .machine_ssa_ranges import identity_limit, linked_intervals
from .registers import protected
from .sbpf import JUMPS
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


def simplify_returns(c):
    """Remove immediate identities on r2 defined by a direct scalar call."""
    if (not c.optimize or not c.typed_integers or c.verify_all or c.outlining
            or c.store_bounds or c.fixed_store_checks or c.expired_loop_slots
            or getattr(c, "ratios", None)):
        return
    blocked = (protected(c) | set(c.labels.values()) | set(c.repeat_bounds)
               | {pc for _, pc in c.sections})
    limits = {}
    for pc, (op, d, s, off, imm, _) in enumerate(c.insns):
        if (d, s, off) == (2, 0, 0) and pc not in blocked:
            limit = identity_limit(op, imm)
            if limit is not None:
                limits[pc] = limit
    if not limits:
        return
    try:
        code = _resolve(c)
        graphs, facts, _ = linked_intervals(code, latches=c.repeat_bounds)
    except OutsideSubset:
        return

    erase = set()
    for graph in graphs.values():
        for pc, reads in graph.reads.items():
            if pc not in limits:
                continue
            # No phis, reloads or copies. The summary starts from arbitrary
            # arguments and covers all exits, even a checked failure.
            kind, site, _ = reads[2]
            if kind == "write" and code[site][0] == 0x85 and facts[pc][2][1] <= limits[pc]:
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
