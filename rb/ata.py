"""Resume after a pinned idempotent ATA call for one terminal SPL transfer."""
import ast

from .language import SPL, address
from .sbpf import FP


ASSOCIATED = address("ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL")


def _roles(node, modes):
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "invoke" and len(node.args) == 3 and not node.keywords):
        return
    program, metas, data = node.args
    if not (isinstance(program, ast.Name) and isinstance(metas, ast.List)
            and len(metas.elts) == len(modes) and isinstance(data, ast.List)):
        return
    names = []
    for item, mode in zip(metas.elts, modes, strict=True):
        if not (isinstance(item, ast.Call) and isinstance(item.func, ast.Name)
                and item.func.id == mode and len(item.args) == 1 and not item.keywords
                and isinstance(item.args[0], ast.Name)):
            return
        names.append(item.args[0].id)
    return names


def resume(c, node, infos):
    """Admit only an exact pair. Do not infer layout from an arbitrary CPI.

    An existing typed token destination keeps its pre-CPI checks. An opaque
    destination may be created by the canonical program. On that path we
    re-read the header and length mirror before rebuilding the transfer.
    No account field or cursor is derived from the previous data length.
    """
    if not (c.typed_integers and c.next_transfer and not c.payment_pending
            and not c.loops and not c.p.remaining and not c.blocks
            and not c.token_creation and not c.created and not c.signed and not c.runtime_cpi_writes
            and c.body_index + 3 == len(c.p.body)):
        return ()
    names = _roles(node, ("write_sign", "write", "read", "read", "read", "read"))
    if not names or c.account(node.args[0].id).target != ASSOCIATED:
        return ()
    if (ast.dump(node.args[2]) != ast.dump(ast.parse("[u8(1)]", mode="eval").body)
            or any(a.alias or a.interface or a.flags & {"fresh", "grow"} for a in c.p.accounts.values())
            or any(row[0] == "invoke" for _, row in c.p.body[:c.body_index])):
        return ()
    payer, dest, wallet, mint, system, token = names
    destination = c.account(dest)
    fixed = destination.flags == {"mut", "token"} and destination.size == 165
    opaque = (destination.flags == {"mut"} and destination.size is None and not destination.fields
              and not destination.minimum and not destination.target and not destination.pinned)
    if not ((fixed or opaque) and c.account(system).target == bytes(32)
            and c.account(token).target == address(SPL)
            and c.account(payer).flags == {"signer", "mut"}
            and all(not c.account(name).flags and c.account(name).target is None
                    for name in (mint, wallet))):
        return ()

    row = c.p.body[c.body_index + 1][1]
    if len(row) != 2 or row[0] != "invoke":
        return ()
    transfer = row[1]
    roles = _roles(transfer, ("write", "write", "sign"))
    if not roles or transfer.args[0].id != token:
        return ()
    source, recipient, owner = roles
    data = transfer.args[2].elts
    if not (recipient == dest and len(set(names + [node.args[0].id, source, owner])) == 9
            and c.account(source).flags == {"mut", "token"} and c.account(source).size == 165
            and c.account(owner).flags == {"signer"}
            and len(data) == 2 and ast.dump(data[0]) == ast.dump(ast.parse("u8(3)", mode="eval").body)
            and isinstance(data[1], ast.Call) and isinstance(data[1].func, ast.Name)
            and data[1].func.id == "u64" and len(data[1].args) == 1 and not data[1].keywords
            and isinstance(data[1].args[0], ast.Name)
            and c.p.inputs.get(data[1].args[0].id, (None, None))[1] == "u64"):
        return ()

    if opaque:
        # All six metas are unique. SolAccountInfo[1].data_len is the
        # second 56-byte record at offset 16, still live in this frame.
        base = c.base(destination)
        bad = c.abi_errors.get("size." + dest, 6)
        c.load(2, base, 80)
        c.load(3, FP, infos + 56 + 16)
        c.check("!=", 2, 3, bad, reg=True)
        c.check("!=", 2, 165, bad)
        c.key_constant(base, 40, address(SPL), c.abi_errors.get("owner." + dest, 7))
        # SPL Transfer checks token state (including frozen accounts) and
        # authority. The caller never dereferences opaque payload bytes.
    return node, transfer
