"""Opt into Solana's privilege error for external terminal TransferChecked roles."""

import ast

from .effects import cpi_role
from .language import SPL, address, check


def validate(program, typed, roles):
    """Prove the selected privilege is demanded by the only successful exit.

    Reject unsupported effects before omitting an entry privilege check. The CPI
    itself retains its writable metas. Earlier errors can now precede the runtime
    privilege failure. No local account write may target a selected role.
    """
    check(type(roles) is tuple and roles and all(type(s) is str for s in roles)
          and len(set(roles)) == len(roles), "expected unique CPI write roles")
    check(typed and not typed.analysis.fallback and typed.analysis.entry
          and len(typed.analysis.invocations) == 1 and not program.pdas
          and (not program.remaining or program.remaining[2] == "lookup")
          and not any(a.alias or a.interface or "runtime_data" in a.flags
                      for a in program.accounts.values()), "expected plain checked CPI roles")
    selected = frozenset(roles)
    check(all((a := program.accounts.get(name)) and a.flags == {"mut"}
              and a.size is None and not a.minimum and not a.fields and not a.pinned
              and a.target is None for name in selected), "expected untyped external write roles")
    entry = typed.analysis.entry
    check(all(name.partition(".")[0] not in selected for name in entry.writes),
          "CPI write role also written by entry")
    # The checked grammar closes every block and loop explicitly. A unique
    # invoke immediately before the final log/accept cannot be conditional.
    heads = [row[0] for _, row in program.body]
    check(heads.count("invoke") == heads.count("accept") == 1
          and not set(heads) & {"create_pda", "move_lamports", "close", "close_pda", "__rbi_close_owned"}
          and heads[heads.index("invoke"):] in (["invoke", "accept"], ["invoke", "__rbi_log64", "accept"]),
          "expected one unconditional terminal CPI")
    call = program.body[heads.index("invoke")][1][1]
    effect = typed.analysis.invocations[0]
    target, metas, payload = call.args
    check(isinstance(target, ast.Name) and target.id == effect.program
          and program.accounts[target.id].target == address(SPL)
          and isinstance(metas, ast.List) and len(metas.elts) == 4
          and isinstance(payload, ast.List) and len(payload.elts) == 3
          and ast.unparse(payload.elts[0]) == "u8(12)"
          and all(isinstance(arg, ast.Call) and ast.unparse(arg.func) == kind
                  for arg, kind in zip(payload.elts[1:], ("u64", "u8"))),
          "expected a pinned classic SPL TransferChecked")
    modes, names, _ = zip(*(cpi_role(m) for m in metas.elts))
    check(modes[:3] == ("write", "read", "write")
          and (modes[3] == "sign" or modes[3] == "sign_with" and names[3] == names[0])
          and tuple(name for name, _, _ in effect.metas) == names
          and tuple(w for _, w, _ in effect.metas) == (True, False, True, False)
          and selected <= {names[0], names[2]}, "expected matching writable transfer metas")
    return selected
