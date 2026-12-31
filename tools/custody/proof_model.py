"""Closed symbolic subset over the checked entry that produced the handler IR."""
import ast
from hashlib import sha256
import operator

import z3 as z

from rb import ir
from rb.build_profile import LOWERING


MAX = 2**64 - 1
SPL = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
ATA = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
CMP = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
       ast.Gt: operator.gt, ast.GtE: operator.ge}


def check(ok, why):
    if not ok:
        raise ValueError(why)


def layout(name, tag, analysis):
    """Verify the full declarations and signer origins, including canonical seeds."""
    timed = name != "vault"
    inputs = (("tag", "u8"), ("id", "u64"), ("amount", "u64")) + (("until", "u64"),) * timed
    fields = (("custody", "pubkey"),) + (("payee", "pubkey"),) * timed + (("remaining", "u64"),)
    if timed:
        fields += (("until", "u64"),)
    if name == "vesting":
        fields += (("start", "u64"), ("total", "u64"))
    signer = not (name == "vesting" and tag == 1)
    maker = {"signer"} if signer else set()
    if tag in (0, 3):
        maker.add("mut")
    roles = [("maker", maker, ()), ("state", {"mut", "fresh" if tag == 0 else "owned"}, fields),
             ("custody", {"mut", "token"}, ()), ("wallet", {"mut", "token"}, ())]
    targets = [("spl", SPL)]
    pdas = [("state", (repr(name), "maker.key", "le64(id)"), False)]
    if tag == 0:
        roles.append(("mint", set(), ()))
        if timed:
            roles.append(("payee", set(), ()))
        targets.insert(0, ("system", "1" * 32))
        pdas.append(("custody", (f"program_id('{ATA}')", "state.key", "spl.key", "mint.key"), True))
    declarations = [(d.prefix, d.fields) for d in analysis.declarations]
    check([f for p, f in declarations if p[0] == "input"] == [inputs], "unexpected wire ABI")
    check([(p[1], set(p[2:]), f) for p, f in declarations if p[0] == "account"] == roles,
          "wrong account order, privileges or layout")
    check([(p[1], ast.literal_eval(p[2])) for p, f in declarations if p[0] == "callee"] == targets,
          "wrong CPI targets")
    check([(d.account, d.seeds, d.external) for d in analysis.derivations] == pdas, "wrong PDA seeds")
    return inputs, fields


class Route:
    """Reconstruct guards, checked arithmetic, field stores and requested calls."""

    def __init__(self, name, tag, source):
        blob, typed = ir.encode_typed(source, **LOWERING)
        check(typed and typed.analysis and typed.analysis.entry and not typed.analysis.functions,
              "expected a checked scalar entry")
        analysis = typed.analysis
        self.source_sha256 = sha256(source.encode()).hexdigest()
        self.ir_sha256 = sha256(blob).hexdigest()
        inputs, self.fields = layout(name, tag, analysis)
        self.domain, self.guards, self.effects = [], [], []
        self.before = {}
        self.vesting = name == "vesting" and tag == 1
        self.signed = z.Bool("maker_signed")
        if analysis.roles[0].signer:
            self.guards.append(self.signed)

        def scalar(key, kind):
            x = self.before[key] = z.Int(key)
            bits = 256 if kind == "pubkey" else int(kind[1:])
            self.domain.extend((0 <= x, x < 2**bits))

        for key, kind in inputs:
            scalar(key, kind)
        for field, kind in self.fields:
            scalar("state." + field, kind)
        for role in analysis.roles:
            scalar(role.name + ".key", "pubkey")
            if role.token:
                for field in ("mint", "authority"):
                    scalar(role.name + "." + field, "pubkey")
                scalar(role.name + ".balance", "u64")
        scalar("custody.delegate_option", "u32")
        scalar("custody.close_authority_option", "u32")
        scalar("clock", "u64")
        self.domain.append(z.Distinct(*[self.before[r.name + ".key"] for r in analysis.roles]))
        self.env = self.before.copy()
        if self.vesting:
            self.product, self.floor = z.Ints("accrued_product vested_floor")
            b = self.before
            self.elapsed = b["clock"] - b["state.start"]
            self.duration = b["until"] - b["state.start"]
            # Consequences proved separately in prove_ratio. Leave all other
            # values arbitrary, including outside the active time interval.
            self.domain.extend([
                z.Implies(self.elapsed >= 0, z.And(self.product >= 0, self.product <= MAX**2)),
                z.Implies(z.And(self.elapsed >= 0, self.elapsed < self.duration),
                          z.And(self.floor >= 0, self.floor <= b["amount"],
                                z.Implies(self.elapsed == 0, self.floor == 0),
                                z.Implies(b["amount"] > 0, self.floor < b["amount"])))])
        self.active = z.BoolVal(True)
        invocations = {call.line: call for call in analysis.invocations}
        self.transfer = None
        for s in analysis.entry.statements:
            check(s.index is None, "unexpected indexed operation")
            if self.effects:
                # An eventual guard failure cannot justify a call already made.
                # Only direct initialization copies may follow state creation.
                copy = (self.effects == ["create_pda(maker, state, system)"] and s.op == "store"
                        and s.target.startswith("state.") and isinstance(s.value.node, (ast.Name, ast.Attribute)))
                check(copy or s.op in ("invoke", "close_pda", "accept"), "late guard or write after CPI")
            if s.op == "require":
                self.guards.append(z.Implies(self.active, self.value(s.value)))
            elif s.op == "if":
                check(z.is_true(self.active), "nested branch")
                self.active = self.value(s.value)
            elif s.op == "end":
                self.active = z.BoolVal(True)
            elif s.op in ("let", "var", "store"):
                new = self.value(s.value)
                if s.op == "store":
                    check(s.target in self.env, "unknown target")
                    new = z.If(self.active, new, self.env[s.target]) if not z.is_true(self.active) else new
                self.env[s.target] = new
            else:
                check(z.is_true(self.active), "conditional external effect")
                if s.op == "invoke":
                    self.invoke(invocations[s.line], tag)
                elif s.op in ("create_pda", "close_pda"):
                    self.effects.append(ast.unparse(s.value.node))
                else:
                    check(s.op == "accept", "unsupported custody statement " + s.op)
        expected = ["transfer"]
        if tag == 0:
            expected.insert(0, "create_pda(maker, state, system)")
        if tag == 3:
            expected.extend(["close_token", "close_pda(state, maker)"])
        check(self.effects == expected, "incorrect custody lifecycle")
        self.admitted = z.And(*self.guards)

    def invoke(self, call, tag):
        check(call.program == "spl", "expected classic SPL")
        if call.payload == (("u8", "9"),):
            check(call.metas == (("custody", True, "none"), ("maker", True, "none"),
                                 ("state", False, "pda")), "incorrect close destination or signer")
            self.effects.append("close_token")
            return
        src, dst, signer, origin = (("wallet", "custody", "maker", "transaction") if tag == 0 else
                                    ("custody", "wallet", "state", "pda"))
        check(call.metas == ((src, True, "none"), (dst, True, "none"), (signer, False, origin)),
              "incorrect transfer direction or signer")
        check(len(call.payload) == 2 and call.payload[0] == ("u8", "3") and call.payload[1][0] == "u64",
              "expected SPL Transfer")
        amount = call.payload[1][1]
        self.transfer = self.env[amount] if amount in self.env else z.IntVal(int(amount))
        self.effects.append("transfer")

    def value(self, expr):
        node = expr.node
        args = [self.value(arg) for arg in expr.children]
        if isinstance(node, ast.Constant):
            return z.IntVal(node.value)
        if isinstance(node, (ast.Name, ast.Attribute)):
            return self.env[ast.unparse(node)]
        if isinstance(node, ast.Compare):
            return CMP[type(node.ops[0])](*args)
        if isinstance(node, ast.Call):
            if ast.unparse(node.func) == "clock_slot":
                return self.before["clock"]
            check(ast.unparse(node.func) in ("u64", "u128"), "unsupported conversion")
            result, = args
        elif isinstance(node, ast.BinOp):
            a, b = args
            if isinstance(node.op, ast.Mult):
                check(self.vesting and a.eq(self.before["amount"]) and b.eq(self.elapsed)
                      and expr.kind == "u128", "unexpected vesting numerator")
                result = self.product
            elif isinstance(node.op, ast.Div):
                check(self.vesting and a.eq(self.product) and b.eq(self.duration)
                      and expr.kind == "u128", "unexpected vesting quotient")
                self.guards.append(z.Implies(self.active, b > 0))
                result = self.floor
            else:
                check(isinstance(node.op, (ast.Add, ast.Sub)), "unsupported arithmetic")
                result = a + b if isinstance(node.op, ast.Add) else a - b
        else:
            raise ValueError("unsupported custody expression")
        check(expr.kind in ("u64", "u128"), "unsupported checked width")
        self.guards.append(z.Implies(self.active, z.And(result >= 0, result < 2**int(expr.kind[1:]))))
        return result
