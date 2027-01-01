"""A resumable CPI with one external writer and a stored account binding."""

import ast

from .language import SPL, SPL22, address, check
from .sbpf import FP


def prefix_words(arg):
    """An optional final, bounded vector of exact-width scalar names."""
    if not (isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name)
            and arg.func.id == "prefix_words"):
        return None
    check(not arg.keywords and 2 <= len(arg.args) <= 65
          and all(isinstance(word, ast.Name) for word in arg.args),
          "prefix_words expects a length and 1..64 named u64 words")
    return arg.args


def group_safe(row):
    """Owned-group members can never be forwarded by this call.

    Invocation lowering checks all roles again. The statement must be
    outside every loop, where members are not in scope.
    """
    if row[0] != "invoke":
        return True
    if len(row) != 2 or not isinstance(row[1], ast.Call) or len(row[1].args) != 3:
        return False
    return bool(binding(*row[1].args[:2]))


def binding(target, accounts):
    """Validate the call shape in both source analysis and decoded IR."""
    from .effects import cpi_role

    if isinstance(target, ast.Name):
        return None
    check(isinstance(target, ast.Call) and isinstance(target.func, ast.Name)
          and target.func.id == "owner_program" and not target.keywords
          and len(target.args) == 3, "expected owner_program(program, context, account.field)")
    program, context, field = target.args
    check(isinstance(program, ast.Name) and isinstance(context, ast.Name)
          and isinstance(field, ast.Attribute) and isinstance(field.value, ast.Name)
          and field.attr not in ("key", "owner")
          and len({program.id, context.id, field.value.id}) == 3,
          "expected distinct program, context and stored pubkey")
    check(isinstance(accounts, ast.List) and accounts.elts, "missing owner invocation context")
    for i, item in enumerate(accounts.elts):
        mode, name, _ = cpi_role(item)
        check((mode == "write" and name == context.id) if not i else mode == "read",
              "owner invocation permits one writable context and only read permissions after it")
    return program.id, context.id, field


def validate_source(bound, roles, lookup):
    program, context, field = bound
    check(all(role in roles for role in (program, context, field.value.id)),
          "unknown owner invocation role")
    callee, writer, source = (roles[name] for name in (program, context, field.value.id))
    check(not (callee.layout or callee.writable or callee.owned or callee.signer or callee.remaining)
          and writer.writable and writer.layout == "prefix" and not writer.owned and not writer.signer
          and source.owned and source.layout in ("", "prefix")
          and lookup(ast.unparse(field)) == "pubkey", "invalid owner invocation roles")


def prepare(c, bound):
    """The only mutable account belongs to a program selected by its owner.

    Its key must match a pubkey stored in caller-owned data. No signer seeds,
    token programs, aliases, dynamic tails, or non-writer account mutations.
    """
    program, context, field = bound
    target, writer, source = (c.account(name) for name in (program, context, field.value.id))
    check(c.typed_integers and not c.fixed and not c.loops
          and (not c.p.remaining or c.p.remaining[2] == "owned_group")
          and not any(a.alias or a.interface or a.flags & {"grow", "fresh", "token_interface"}
                      for a in c.p.accounts.values())
          and not target.flags and target.target is None and not target.pinned
          and writer.flags == {"mut", "prefix"} and writer.minimum > 0
          and "owned" in source.flags and source.flags <= {"owned", "mut", "prefix", "signer"}
          and source.lookup(field.attr)[1] == "pubkey", "invalid owner invocation roles")
    invalid = 2 << 32
    c.compare_keys((c.base(writer, 4), 8), (c.base(source, 5), source.lookup(field.attr)[0]),
                   c.error(invalid))
    check_owner(c, target, writer)
    base = c.base(target, 4)
    c.load(5, FP, c.pid)
    c.compare_keys((base, 8), (5, 0), c.error(invalid), equal=False)
    for key in (address(SPL), address(SPL22)):
        different = c.label()
        for offset in range(0, 32, 8):
            c.load(2, base, 8 + offset)
            c.const(3, int.from_bytes(key[offset:offset+8], "little"))
            c.branch("!=", 2, 3, different, reg=True)
        c.jump(c.error(invalid))
        c.mark(different)
    return target, writer


def check_owner(c, target, writer):
    c.compare_keys((c.base(writer, 4), 40), (c.base(target, 5), 8),
                   c.error(c.abi_errors.get("owner." + writer.name, 18 << 32)))


def reply_policy(program, roles):
    """Opt one owner-bound CPI into consuming its returned bytes.

    The caller must treat these bytes as an untrusted response, independently
    validate the response and make no subsequent use of ownership as authority.
    This never changes the account, signer, owner or key checks in prepare.
    """
    check(type(roles) is tuple and len(roles) == 2 and all(type(k) is str for k in roles),
          "expected a (program, context) reply binding")
    calls = [row[1] for _, row in program.body if row[0] == "invoke"]
    check(len(calls) == 1 and isinstance(calls[0], ast.Call) and len(calls[0].args) == 3,
          "reply binding needs one owner invocation")
    bound = binding(*calls[0].args[:2])
    check(bound and bound[:2] == roles, "reply policy does not match owner invocation")
    return roles


def resume(c, target, writer, info):
    # SolAccountInfo.data_len and the serialized account header must agree.
    # Reload the prefix bound before any following field access. The cursor
    # for subsequent accounts was saved before CPI, never recomputed here.
    if getattr(c, "owner_reply", None) != (target.name, writer.name):
        check_owner(c, target, writer)
    bad = c.abi_errors.get("size." + writer.name, 4 << 32)
    c.load(2, c.base(writer, 4), 80)
    c.load(3, FP, info + 16)
    c.check("!=", 2, 3, bad, reg=True)
    c.check("<", 2, writer.minimum, bad)
    if c.reg_input:
        c.load(0, FP, c.in_data)
