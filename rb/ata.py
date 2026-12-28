"""Allow an idempotent ATA check before a final classic SPL transfer."""
import ast

from .language import SPL, address


ASSOCIATED = address("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")


def existing_transfer(c, node):
    """A prechecked initialized destination cannot enter the creation path.

    For the canonical ATA program, CreateIdempotent on an existing classic
    account succeeds only after checking its address, mint and authority.
    It therefore cannot change any account layout before the second CPI.
    The actual CPI and all runtime validation stay in the emitted image.
    """
    if not (c.typed_integers and c.next_transfer and not c.payment_pending
            and not c.loops and not c.p.remaining and not c.blocks
            and not c.token_creation and not c.created and not c.signed and not c.runtime_cpi_writes
            and c.body_index + 3 == len(c.p.body)):
        return False
    if not (isinstance(node, ast.Call) and len(node.args) == 3 and not node.keywords):
        return False
    program, metas, data = node.args
    if not (isinstance(program, ast.Name) and c.account(program.id).target == ASSOCIATED
            and isinstance(metas, ast.List) and len(metas.elts) == 6
            and ast.dump(data) == ast.dump(ast.parse("[u8(1)]", mode="eval").body)):
        return False
    if (any(a.alias or a.interface or a.flags & {"fresh", "grow"} for a in c.p.accounts.values())
            or any(row[0] == "invoke" for _, row in c.p.body[:c.body_index])):
        return False
    names = []
    modes = ("write_sign", "write", "read", "read", "read", "read")
    for item, mode in zip(metas.elts, modes, strict=True):
        if not (isinstance(item, ast.Call) and isinstance(item.func, ast.Name)
                and item.func.id == mode and len(item.args) == 1 and not item.keywords
                and isinstance(item.args[0], ast.Name)):
            return False
        names.append(item.args[0].id)
    payer, dest, wallet, mint, system, token = names
    if not (c.account(system).target == bytes(32) and c.account(token).target == address(SPL)
            and c.account(payer).flags == {"signer", "mut"}
            and c.account(dest).flags == {"mut", "token"} and c.account(dest).size == 165
            and all(not c.account(name).flags and c.account(name).target is None
                    for name in (mint, wallet))):
        return False

    row = c.p.body[c.body_index + 1][1]
    if len(row) != 2 or row[0] != "invoke" or not c.classic_payment(row[1]):
        return False
    target, roles, payload = row[1].args
    source, recipient, owner = (role.args[0].id for role in roles.elts)
    amount = payload.elts[1]
    return (target.id == token and recipient == dest
            and len(set(names + [program.id, source, owner])) == 9
            and c.account(source).flags == {"mut", "token"} and c.account(source).size == 165
            and c.account(owner).flags == {"signer"}
            and len(amount.args) == 1 and isinstance(amount.args[0], ast.Name)
            and c.p.inputs.get(amount.args[0].id, (None, None))[1] == "u64")
