"""Offline paired preflight for deterministic transactions. Never submit a transaction.

The caller supplies two simulations on a fixed snapshot. Their result is
(accounts, error, (inner instructions, signed bytes, fee), consumed units).
An explicit limit changes the signed bytes. Each replay must still agree
on all observations within that pair, and preserve the successful side's
account effects, inner instructions and fee across pairs.
"""
from typing import NamedTuple


class Plan(NamedTuple):
    action: str
    limit: int | None = None


def compare_limits(left, right, *, limit=None, default=200_000, maximum=1_400_000,
                   effects=lambda r: (r[0], r[2][0])):
    requested = default if limit is None else limit
    if not 0 < requested <= maximum:
        raise ValueError("invalid compute limit")

    def pair(budget):
        a, b = left(budget), right(budget)
        if a[2][1:] != b[2][1:]:
            raise ValueError("transactions or fees differ")
        return a, b

    a, b = pair(limit)
    if a[:3] == b[:3]:
        return Plan("equal" if a[1] is None else "same rejection")
    if (a[1] is None) == (b[1] is None):
        return Plan("different")
    good, bad = (a, b) if a[1] is None else (b, a)
    if bad[3] != requested or not any(
        code in bad[1] for code in ("ComputationalBudgetExceeded", "ProgramFailedToComplete")
    ):
        return Plan("different")
    if requested == maximum:
        return Plan("blocked")

    def same_success(x, y):
        return (x[1] is None and x[:3] == y[:3] and effects(x) == effects(good) and x[2][2] == good[2][2])

    x, y = pair(maximum)
    if not same_success(x, y):
        return Plan("blocked")
    # Local simulation only. Recheck the exact suggestion even when the
    # program reads the current budget or the instruction list.
    suggested = min(maximum, (max(requested + 1, x[3], y[3]) * 11 + 9) // 10)
    if not same_success(*pair(suggested)):
        return Plan("blocked")
    return Plan("rebuild", suggested)
