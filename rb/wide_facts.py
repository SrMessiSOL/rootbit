"""A sufficient proof for nonnegative word-sized u128 and i128 calls."""
import ast

from . import opt
from .language import check
from .native_facts import hull


def arguments(c, call, nested):
    """Recover mathematical ranges at a site, or give up for the whole tuple."""
    if nested is not None:
        # The wide lowering constructs exactly one call after evaluating the
        # children of each source call. Use that source frame alone.
        source, parameters = nested
        check(source.func.id == call.func.id and len(source.args) * 2 == len(call.args),
              "wide call argument mismatch")
        limits = tuple(opt.bounds(arg, parameters) for arg in source.args)
    elif c.intervals is not None:
        ranges = c.intervals.ranges
        # These arguments still execute in order before the native call.
        # On success, both kinds are nonnegative words iff every high
        # limb is zero. Caller field facts never enter a callee's scope.
        bounds = c.field_facts.bounds if c.field_facts is not None else opt.bounds
        if any(bounds(hi, ranges) != (0, 0) for hi in call.args[1::2]):
            return None
        limits = tuple(bounds(lo, ranges) for lo in call.args[::2])
    else:
        return None
    return None if None in limits else limits


def record(c, call, nested):
    """Merge every emitted site before linking its callee, including unknowns."""
    name = call.func.id
    params, body = c.p.functions[name]
    site = arguments(c, call, nested)
    if not hasattr(c, "wide_inputs"):
        c.wide_inputs = {}
    previous = c.wide_inputs.get(name, site)
    c.wide_inputs[name] = (None if previous is None or site is None else
                           tuple(hull(a, b) for a, b in zip(previous, site, strict=True)))
    return site is not None and total(c, body, dict(zip(params, site, strict=True)))


def total(c, body, scope):
    """All intermediate operations must be defined in both arithmetic domains."""
    if scope is None:
        return False
    # Keep the ordinary lowering for calls and for trees near the scalar
    # expression depth limit. The wide frontend still validates every body.
    operators = 0
    for node in ast.walk(body):
        if isinstance(node, ast.Call):
            return False
        if isinstance(node, ast.BinOp):
            operators += 1
            if operators > 32 or not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod)):
                return False
    return c.native_facts.infer(body, scope).total
