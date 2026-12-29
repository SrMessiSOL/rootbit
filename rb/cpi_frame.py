"""Local reuse for checked invocations. Never retain account contents."""
import ast

from .sbpf import FP, LOAD


def signature(callee, metas, ix, meta, infos):
    return (callee.name, ix, meta, infos,
            tuple((a.name, writable, signer) for a, writable, signer in metas))


def adjacent(c, layout):
    """The previous invoke dominates this one without intervening stack writes."""
    prior = getattr(c, "_cpi_frame", None)
    if not prior or not c.payment_pending:
        return False
    idx, previous, end = prior
    if idx + 1 != c.body_index or layout != previous:
        return False
    # Only the optional instruction-data pointer reload may intervene.
    return len(c.insns) == end or (
        len(c.insns) == end + 1 and c.insns[end][:5] == (LOAD[8], 0, FP, c.in_data, 0))


def key_copies(payload, raw):
    """Map each first account-key slot to its additional payload destinations."""
    first, copies = {}, {}
    for width, expr in payload:
        if (width == 32 and isinstance(expr, ast.Attribute) and expr.attr == "key"
                and isinstance(expr.value, ast.Name)):
            slot = first.setdefault(expr.value.id, raw)
            if slot != raw:
                copies.setdefault(slot, []).append(raw)
                copies[raw] = None
        raw += width
    return copies
