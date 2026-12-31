"""Checked u64 leaf ABI. Arguments in r2..r5, value in r2, status in r0."""

import ast
from .sbpf import FP
from .language import check


def invoke(c, name, node, params, body, env, depth):
    check(
        1 <= len(params) <= 4
        and all(
            isinstance(n.func, ast.Name)
            and n.func.id.startswith("__rbi_leaf_")
            and n.func.id in c.p.functions
            for n in ast.walk(body)
            if isinstance(n, ast.Call)
        ),
        "invalid native leaf",
    )
    # Even if all calls disappear, link() must validate the full call DAG.
    if not hasattr(c, "leaves"):
        c.leaves = {}
    total = False
    if c.native_facts is not None:
        scope = {}
        fields = None
        if not env and c.intervals is not None:
            scope = c.intervals.ranges
            fields = c.field_facts
            replacement = c.native_facts.expand(node, scope)
            if replacement is not None:
                c.value(replacement, env, depth + 1)
                return
        elif c.native_env is not None and env is c.native_env[0]:
            scope = c.native_env[1]
        c.native_facts.record(name, node.args, scope, fields=fields, orders=c.field_ranges)
        # A site can be total even when another site needs a checked body.
        total = c.native_facts.infer(node, scope, fields=fields, orders=c.field_ranges).total
    saved = c.frame
    keep = c.reserve(8) if c.reg_input else None
    if keep is not None:
        c.store(FP, keep, 0)
    slots = []
    for arg in node.args:
        c.value(arg, env, depth + 1)
        slots.append(c.reserve(8))
        c.store(FP, slots[-1], 2)
    for reg, slot in enumerate(slots, 2):
        c.load(reg, FP, slot)
    c.frame = saved
    c.leaves.setdefault(name, []).append(len(c.insns))
    c.emit(0x85, src=1, text="local " + name)
    if not total:
        c.check("!=", 0, 0, 11)
    if keep is not None:
        c.load(0, FP, keep)


def append(c):
    base = c.peak
    saved = c.frame, c.failures
    # Emit callers first so every local call is forward and all sites are known.
    depths = {}
    for name, (_, body) in c.p.functions.items():
        if not (name.startswith("__rbi_leaf_") or (c.typed_integers and name.startswith("__rbi_wide_"))):
            continue
        children = [n.func.id for n in ast.walk(body) if isinstance(n, ast.Call)]
        check(all(k in depths for k in children), "expected earlier native dependency")
        depths[name] = 1 + max((depths[k] for k in children), default=0)
        check(depths[name] <= 8, "native depth exceeds eight")
    # Only siblings at equal call depth can share this frame region.
    # A call edge strictly decreases depth, so their lifetimes cannot overlap.
    level = None
    for name in sorted(reversed(depths), key=depths.get, reverse=True):
        if name not in c.leaves:
            continue
        if level != depths[name]:
            level = depths[name]
            base = c.peak
        sites = c.leaves[name]
        c.frame = base
        c.failures = {11: c.label()}
        c.sections.append(("native " + name, len(c.insns)))
        for pc in sites:
            op, d, s, off, _, text = c.insns[pc]
            c.insns[pc] = (op, d, s, off, len(c.insns) - pc - 1, text)
        params, body = c.p.functions[name]
        if name.startswith("__rbi_wide_"):
            from .wide_calls import emit
            emit(c, name, params, body)
            continue
        env = {}
        for reg, key in enumerate(params, 2):
            env[key] = c.reserve(8)
            c.store(FP, env[key], reg)
        if c.native_facts is not None:
            c.native_env = env, c.native_facts.parameters(name, params)
        try:
            c.value(body, env)
        finally:
            c.native_env = None
        c.finish(0)
        for status, label in c.failures.items():
            if c.native_facts is not None and not any(
                    row[3] == label for row in c.insns[c.sections[-1][1]:]):
                continue
            c.mark(label)
            c.finish(status)
    c.frame, c.failures = saved
    if c.leaves and getattr(c, "flow_values", False):
        from .machine_ssa_returns import simplify_returns
        simplify_returns(c)
