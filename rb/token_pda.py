"""Checked creation of a classic SPL token PDA, including a prefunded address."""

import ast
import re

from .language import SPL, address, check
from .sbpf import FP


TOKEN_SPACE = 165
RENT_BYTES = TOKEN_SPACE + 128
RENT_SYSVAR = 0xBF7188F6  # sol_get_rent_sysvar


def check_source(call, roles, callees, pdas, rows, line):
    check(all(isinstance(a, ast.Name) for a in call.args), "expected named creation roles")
    payer, dst, system, token, mint, owner = (a.id for a in call.args)
    check(roles[payer].signer and dst in pdas and not pdas[dst].external
          and mint in roles and owner in roles, "expected payer, local PDA, mint and authority")
    check(callees.get(system) == bytes(32) and callees.get(token) == address(SPL),
          "pin System and classic SPL Token")
    check(rows[-1][1] == "accept" and (line == rows[-2][0] or
          len(rows) >= 3 and line == rows[-3][0] and re.match(r"log64\s*\(", rows[-2][1])),
          "token creation must be terminal")


def prepare(c):
    """Recheck the decoded IR before selecting the address-first entry path."""
    body = [row for _, row in c.p.body]
    creates = [row for row in body if row[0] == "create_pda"]
    if not any(len(row) == 2 and isinstance(row[1], ast.Call) and len(row[1].args) == 6
               for row in creates):
        return None
    check(c.typed_integers and len(creates) == 1 and not c.p.remaining
          and not c.dispatch_tail and not c.counted_input, "expected one checked token creation")
    call = creates[0][1]
    check(isinstance(call.func, ast.Name) and call.func.id == "create_pda" and not call.keywords
          and all(isinstance(a, ast.Name) for a in call.args), "invalid token creation")
    check([row[0] for row in body[body.index(creates[0]):]] in
          (["create_pda", "accept"], ["create_pda", "__rbi_log64", "accept"])
          and not any(row[0] in ("invoke", "close", "__rbi_close_owned", "close_pda",
                                 "move_lamports", "validate_pda") for row in body),
          "token creation must be the only terminal account effect")
    roles = tuple(c.account(a.id) for a in call.args)
    payer, dst, system, token, mint, owner = roles
    check(system.target == bytes(32) and token.target == address(SPL)
          and [a for a in c.p.accounts.values() if a.target is not None] in
          ([system, token], [token, system]), "pin only System and classic SPL Token")
    check(all(a.flags <= {"mut", "signer", "owned"} and not
              (a.alias or a.pinned or a.interface or a.minimum) for a in c.p.accounts.values()),
          "token creation supports ordinary fixed roles")
    check(payer.flags == {"mut", "signer"} and dst.flags == {"mut"} and dst.size is None
          and not mint.flags and mint.size == 82 and owner.target is None
          and len({a.name for a in roles[:5]}) == 5, "invalid token creation roles")
    check(len(c.p.pdas) == 1 and c.p.pdas[0][1] == dst.name
          and all((isinstance(s, ast.Constant) and isinstance(s.value, str)) or
                  (isinstance(s, ast.Attribute) and s.attr == "key" and isinstance(s.value, ast.Name)
                   and s.value.id in c.p.accounts) for s in c.p.pdas[0][2]),
          "expected one canonical local PDA from literal or account keys")
    return roles


def validate(c, roles):
    """At this point only full account headers and actual ABI lengths are known."""
    _, dst, _, token, mint, _ = roles
    c.derive(dst.name, c.p.pdas[0][2])
    # Check local roles and writable destinations before the CPI-only mint.
    ordinary = [a for a in c.p.accounts.values() if a.target is None and a is not mint]
    for i, a in enumerate([*ordinary, mint]):
        base = c.base(a)
        for flag, offset in (("mut", 2), ("signer", 1)):
            if flag in a.flags:
                c.load(2, base, offset, 1)
                c.check("!=", 2, 1, c.abi_errors.get(flag+"."+a.name, 2 + offset))
        if "owned" in a.flags or a is mint:
            if a is mint:
                c.pointer(4, c.base(token, 4), 8)
            else:
                c.load(4, FP, c.pid)
            c.compare_keys((base, 40), (4, 0), c.error(c.abi_errors.get("owner."+a.name, 9)))
        if a.size is not None:
            c.load(2, base, 80)
            c.check("!=", 2, a.size, c.abi_errors.get("size."+a.name, 6))
        if i == 0 and c.header_rules:
            from .header_guards import emit_fields
            check(a is next(iter(c.p.accounts.values())), "header guard needs first local role")
            emit_fields(c, base)


def check_callees(c, system, token):
    for callee in (system, token):
        status = c.abi_errors.get("target."+callee.name, 5)
        base = c.base(callee)
        c.key_constant(base, 8, callee.target, status)
        c.load(2, base, 3, 1)
        c.check("!=", 2, 1, status)


def create(c, node):
    check(not c.blocks and not c.loops, "token creation requires entry scope")
    payer, dst, system, token, mint, owner = c.token_creation
    check(tuple(a.id for a in node.args) == tuple(a.name for a in c.token_creation)
          and dst.name in c.signed, "token creation roles changed")
    # All subsequent CPIs rebuild their infos from the actual ABI header.
    # In particular, Allocate changes the PDA length and Assign changes its owner.
    def invoke(program, metas, payload):
        expr = f"invoke({program.name}, [{metas}], [{payload}])"
        c.invoke(ast.parse(expr, mode="eval").body)

    check_callees(c, system, token)
    base = c.base(dst)
    used = 9 << 32  # AccountAlreadyInitialized
    c.load(2, base, 80)
    c.check("!=", 2, 0, used)
    c.key_constant(base, 40, bytes(32), used)
    saved = c.frame
    rent = c.reserve(24)
    c.pointer(1, FP, rent)
    c.emit(0x85, imm=RENT_SYSVAR, text="call sol_get_rent_sysvar")
    c.check("!=", 0, 0, 13)
    # The checked rent model uses a unit multiplier, exactly as rentvar does.
    c.load(2, FP, rent + 8)
    c.const(3, 0x3ff0000000000000)
    c.check("!=", 2, 3, 4 << 32, reg=True)
    c.load(2, FP, rent)
    c.const(3, ((1 << 64) - 1) // RENT_BYTES)
    c.check(">", 2, 3, 24 << 32, reg=True)
    c.alu("*", 2, RENT_BYTES)
    c.load(3, c.base(dst), 72)
    funded = c.label()
    c.branch("<=", 2, 3, funded, reg=True)
    c.alu("-", 2, 3, reg=True)
    c.store(FP, rent, 2)
    name = "__rbi_token_shortfall"
    check(name not in c.locals and name not in c.pinned, "reserved token shortfall")
    c.locals[name] = (rent, False)
    try:
        invoke(system, f"write_sign({payer.name}),write({dst.name})",
               f"u8(2),u8(0),u8(0),u8(0),u64({name})")
    finally:
        del c.locals[name]
    c.mark(funded)
    c.frame = saved
    signer = f"write_sign({dst.name})"
    invoke(system, signer, f"u8(8),u8(0),u8(0),u8(0),u64({TOKEN_SPACE})")
    invoke(system, signer, f"u8(1),u8(0),u8(0),u8(0),pubkey({token.name}.key)")
    invoke(token, f"write({dst.name}),read({mint.name})", f"u8(18),pubkey({owner.name}.key)")
