"""Exact token operations and checked account transitions across adjacent CPIs."""
import ast

from .language import SPL, SPL22, address
from .sbpf import FP


def fixed_token_setup(metas, data):
    """Pinned Token-2022 setup operations on preallocated storage only.

    These instructions neither resize nor transfer ownership, nor invoke
    extension hooks. Match literal discriminants and exact wire widths.
    """
    if not all(isinstance(x, ast.Call) and isinstance(x.func, ast.Name)
               and len(x.args) == 1 and not x.keywords for x in metas + data):
        return False
    roles = tuple(x.func.id for x in metas)
    if roles == ("write",):
        layouts = (
            (40, 0, "pubkey", "pubkey"),        # group pointer
            (39, 0, "pubkey", "pubkey"),        # metadata pointer
            (20, "u8", "pubkey", 0),           # no freeze authority
            (22,),                              # immutable owner
            (20, "u8", "pubkey", 1, "pubkey"),  # InitializeMint2
            (25, 1, "pubkey"),                  # close authority
            (26, 0, 1, "pubkey", 1, "pubkey", "u8", "u8", "u64"),
            (28, 0, "u8"),                      # default account state
            (32,),                              # non-transferable
            (33, 0, "pubkey", "u8", "u8"),      # interest bearing
            (35, "pubkey"),                     # permanent delegate
        )
    elif roles == ("write", "sign"):
        layouts = ((30, 0), (26, 5, "u8", "u8", "u64"), (28, 1, "u8"), (33, 1, "u8", "u8"))
    elif roles == ("write", "write", "sign"):
        layouts = ((14, "u64", "u8"),)          # MintToChecked
    elif roles == ("write", "read"):
        layouts = ((18, "pubkey"),)            # InitializeAccount3
    else:
        return False
    return any(len(data) == len(layout) and all(
        ast.unparse(x) == f"u8({field})" if isinstance(field, int)
        else x.func.id == field for x, field in zip(data, layout))
        for layout in layouts)


def _straight(c):
    return (c.typed_integers and not c.loops and not c.blocks and not c.p.remaining
            and not c.runtime_cpi_writes and not c.token_creation
            and not any(a.alias or a.interface or a.flags & {"grow", "fresh", "token_interface"}
                        for a in c.p.accounts.values()))


def _roles(roles, modes):
    if (isinstance(roles, ast.List) and len(roles.elts) == len(modes)
            and all(isinstance(r, ast.Call) and not r.keywords and len(r.args) == 1
                    and isinstance(r.args[0], ast.Name) and isinstance(r.func, ast.Name)
                    and r.func.id == m for r, m in zip(roles.elts, modes))):
        return tuple(r.args[0].id for r in roles.elts)


def _length(c, account, info, size, error):
    base = c.base(account)
    c.load(2, base, 80)
    c.load(3, FP, info+16)
    c.check("!=", 2, 3, error, reg=True)
    c.check("!=", 2, size, error)
    return base


def resume_allocation(c, node, infos):
    """After System, verify both live lengths and owner before allowing setup."""
    target, roles, data = node.args
    if (not isinstance(target, ast.Name) or c.account(target.id).target != bytes(32)
            or c.payment_pending or not c.next_transfer or not _straight(c)):
        return False
    names = _roles(roles, ("write_sign", "write_sign"))
    if not names or len(set(names)) != 2 or len(data.elts) != 7:
        return False
    payer, state = map(c.account, names)
    if (state.size is not None or state.minimum or state.fields or state.target is not None
            or not all(a.flags == {"mut", "signer"} or (a.flags == {"mut"} and a.name in c.signed)
                       for a in (payer, state))):
        return False
    if [ast.unparse(x) for x in data.elts[:4]] != ["u8(0)"]*4:
        return False
    funds, space, owner = data.elts[4:]
    if not (ast.unparse(funds.func) == ast.unparse(space.func) == "u64"
            and isinstance(space.args[0], ast.Constant) and type(space.args[0].value) is int
            and 0 < space.args[0].value <= 10240):
        return False
    row = c.p.body[c.body_index+1][1]
    if not (len(row) == 2 and row[0] == "invoke" and isinstance(row[1], ast.Call)
            and not row[1].keywords and len(row[1].args) == 3):
        return False
    token, args, payload = row[1].args
    if not (isinstance(token, ast.Name) and c.account(token.id).target == address(SPL22)
            and ast.unparse(owner) == f"pubkey({token.id}.key)"
            and isinstance(args, ast.List) and isinstance(payload, ast.List)
            and fixed_token_setup(args.elts, payload.elts)
            and ast.unparse(args.elts[0]) == f"write({state.name})"):
        return False
    # Two distinct infos. The destination is the second 56-byte record.
    base = _length(c, state, infos+56, space.args[0].value, 7)
    c.cached_key = None
    c.key_constant(base, 40, address(SPL22), 7)
    return True


def retiring(c, node):
    """Recognize an exact final pair. Require an empty token amount before closing."""
    target, roles, data = node.args
    if (c.body_index != len(c.p.body)-3 or not isinstance(target, ast.Name)
            or c.account(target.id).target != address(SPL) or ast.unparse(data) != "[u8(9)]"
            or not _straight(c)):
        return None
    row = c.p.body[c.body_index+1][1]
    names = _roles(roles, ("write", "write", "sign"))
    if not names or len(set(names)) != 3:
        return None
    vault, dst, src = map(c.account, names)
    if not (len(row) == 2 and row[0] == "close_pda" and isinstance(row[1], ast.Call)
            and ast.unparse(row[1]) == f"close_pda({src.name}, {dst.name})"
            and vault.flags == {"mut", "token"} and vault.size == 165
            and src.name in c.signed and {"mut", "owned"} <= src.flags
            and "mut" in dst.flags):
        return None
    c.load(2, c.base(vault), vault.fields["balance"][0])
    c.check("!=", 2, 0, 13)
    return vault


def resume_retirement(c, vault, infos):
    # CloseAccount has returned successfully. Vault is the first unique role.
    base = _length(c, vault, infos, 0, 13)
    c.load(2, base, 72)
    c.check("!=", 2, 0, 13)
    c._retire_after = c.body_index + 1
