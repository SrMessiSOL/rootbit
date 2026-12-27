"""Two-word checked native expressions. No account access or instruction effects."""

import ast
from copy import deepcopy

from . import codec
from .language import check, expression
from .numeric import Lower
from .sbpf import FP
from .wide import M

PREFIX = "__rbi_wide_"


def symbol(kind, name):
    return PREFIX + kind + "_" + name


def declaration(body):
    sig = body.signature

    class Operands(ast.NodeTransformer):
        def visit_Call(self, node):
            node.func.id = symbol(sig.result, node.func.id)
            return self.generic_visit(node)

        def visit_UnaryOp(self, node):
            check(isinstance(node.op, ast.USub), "unsupported native operator")
            # Keep every intermediate in range. The positive magnitude of
            # i128::MIN cannot be evaluated in a checked signed expression.
            if (sig.result == "i128" and isinstance(node.operand, ast.Constant)
                    and node.operand.value == 1 << 127):
                return self.visit(ast.parse(f"0 - {(1 << 127) - 1} - 1", mode="eval").body)
            return ast.BinOp(ast.Constant(0), ast.Sub(), self.visit(node.operand))

        def visit_Constant(self, node):
            # The numeric operand format stores u64 literals. Reconstruct a
            # larger positive literal with monotone checked intermediates.
            if node.value <= M:
                return node
            hi, lo = divmod(node.value, M + 1)
            return ast.parse(f"{hi} * {M} + {hi} + {lo}", mode="eval").body

    tree = Operands().visit(deepcopy(body.statements[0].value.node))
    params = ", ".join(n for n, _ in sig.parameters)
    return f"fn {symbol(sig.result, sig.name)}({params}) = {ast.unparse(tree)}"


def invoke_source(lower, kind, name, operands):
    check(1 <= len(operands) <= 2 and all(v.kind == kind for v in operands),
          "expected one or two operands of the native result type")
    args = ", ".join(w for v in operands for w in lower.twos(*v))
    lo, hi = lower.bind("0", True), lower.bind("0", True)
    lower.out.append(f"__rbi_call {lo} {hi} = {symbol(kind, name)}({args})")
    return lower.unpack(kind, (lo, hi))


def invoke(c, words, *, nested=None):
    check(c.typed_integers and len(words) == 5 and words[3] == "=", "malformed wide call")
    _, lo, hi, _, call = words
    check(lo != hi and all(k in c.locals and c.locals[k][1] for k in (lo, hi)),
          "wide result requires distinct mutable locals")
    check(isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
          and call.func.id.startswith(PREFIX) and call.func.id in c.p.functions
          and not call.keywords and len(call.args) in (2, 4)
          and len(call.args) == 2 * len(c.p.functions[call.func.id][0]), "wide call arity")
    name = call.func.id
    proved = False
    if c.native_facts is not None:
        from .wide_facts import record
        proved = record(c, call, nested)
    saved = c.frame
    keep = c.reserve(8) if c.reg_input else None
    if keep is not None:
        c.store(FP, keep, 0)
    slots = []
    for arg in call.args:
        c.value(arg)
        slots.append(c.reserve(8))
        c.store(FP, slots[-1], 2)
    for reg, slot in enumerate(slots, 2):
        c.load(reg, FP, slot)
    c.frame = saved
    if not hasattr(c, "leaves"):
        c.leaves = {}
    c.leaves.setdefault(name, []).append(len(c.insns))
    c.emit(0x85, src=1, text="local " + name)
    if not proved:
        c.check("!=", 0, 0, 11)
    c.store(FP, c.locals[lo][0], 2)
    c.store(FP, c.locals[hi][0], 3)
    if keep is not None:
        c.load(0, FP, keep)


def emit(c, name, params, body):
    """Reuse the normal integer rules inside a pure, isolated local frame."""
    kind = name[len(PREFIX):].partition("_")[0]
    check(kind in ("u128", "i128") and len(params) in (1, 2), "invalid wide declaration")
    inputs = getattr(c, "wide_inputs", {}).get(name)
    scope = None if inputs is None else dict(zip(params, inputs, strict=True))
    narrow = False
    if scope is not None:
        from .wide_facts import total
        narrow = total(c, body, scope)
    lower = Lower()
    local, slots, children = {}, {}, []
    for i, param in enumerate(params):
        limbs = []
        for j in range(2):
            if narrow and j == 1:
                limbs.append("0")
                continue
            key = f"__rbi_arg{i}_{j}"
            slot = c.reserve(8)
            if j == 0:
                slots[param] = slot
            c.store(FP, slot, 2 + 2 * i + j)
            local[key] = slot, False
            limbs.append(key)
        lower.locals[param] = lower.unpack(kind, limbs)

    def compute(n):
        if isinstance(n, ast.BinOp):
            return lower.binary(n.op, compute(n.left), compute(n.right))
        if isinstance(n, ast.Call):
            check(isinstance(n.func, ast.Name) and n.func.id.startswith(PREFIX + kind + "_")
                  and not n.keywords, "invalid wide dependency")
            values = [compute(arg) for arg in n.args]
            if scope is not None:
                children.append((n, scope))
            return invoke_source(lower, kind, n.func.id[len(PREFIX + kind + "_"):], values)
        check(isinstance(n, (ast.Name, ast.Constant)), "expected scalar operand")
        return lower.expr(n, kind)

    result = compute(body)
    lo, hi = (lower.bind(w) for w in lower.twos(*result))
    saved = (c.locals, c.reg_input, c.p.names, c.blocks, c.called, c.slot_reuse, c.proof_facts)
    c.locals, c.reg_input, c.p.names, c.blocks = local, False, set(local), []
    c.called, c.slot_reuse, c.proof_facts = False, {}, {}
    c.failures[13] = c.label()
    try:
        if narrow:
            # The normal lowering above still validates operands and operators.
            # Only the isolated native frame can supply these parameter facts.
            saved_env = c.native_env
            c.native_env = slots, scope
            try:
                c.value(body, slots)
                c.const(3, 0)
                c.finish(0)
            finally:
                c.native_env = saved_env
            return
        pending = iter(children)
        for row in codec.decode(codec.encode("\n".join(lower.out))):
            if row[0] == "__rbi_call":
                row = row[:4] + [expression(row[4:])]
                if scope is not None:
                    child = next(pending, None)
                    check(child is not None, "unexpected wide call")
                    invoke(c, row, nested=child)
                    continue
            c.statement(row)
        check(next(pending, None) is None, "missing wide call")
        check(not c.blocks, "unclosed wide expression")
        c.load(2, FP, c.locals[lo][0])
        c.load(3, FP, c.locals[hi][0])
        c.finish(0)
        for label in c.failures.values():
            c.mark(label)
            c.finish(11)
    finally:
        (c.locals, c.reg_input, c.p.names, c.blocks, c.called,
         c.slot_reuse, c.proof_facts) = saved
