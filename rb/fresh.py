"""One atomic, fixed-space, program-owned PDA creation through the System Program."""

import ast
from .language import check
from .sbpf import FP


def create(c, node):
    check(c.typed_integers and not c.blocks and not c.loops, "create_pda must be unconditional")
    check(
        isinstance(node, ast.Call)
        and not node.keywords
        and len(node.args) == 4
        and all(isinstance(n, ast.Name) for n in node.args),
        "expected payer, PDA, system and rent",
    )
    payer, dst, system, rent = (c.account(n.id) for n in node.args)
    check(
        "signer" in payer.flags and "mut" in payer.flags and payer != dst,
        "expected writable signer payer",
    )
    check(system.target == bytes(32) and rent.flags == {"rentvar"}, "pin System and Rent")
    check(
        dst.flags == {"fresh", "mut"} and dst.name in c.signed and dst.name not in c.created,
        "expected uninitialized local PDA",
    )
    size = dst.size
    check(size is not None and 0 < size <= 10240, "invalid space")
    # Space and owner are compiler constants. The ABI guarantees fresh accounts
    # have no data. The CPI must see that original length, not the final layout.
    expr = f"invoke({system.name}, [write_sign({payer.name}),write_sign({dst.name})], [u8(0),u8(0),u8(0),u8(0),u64({size + 128} * {rent.name}.per_byte),u64({size}),pubkey(program_id())])"
    dst.size = None
    try:
        c.invoke(ast.parse(expr, mode="eval").body)
    finally:
        dst.size = size
    c.load(2, c.base(dst), 80)
    c.check("!=", 2, size, 6)
    c.load(4, FP, c.pid)
    c.compare_keys((c.base(dst), 40), (4, 0), c.error(9))
    if c.reg_input:
        c.load(0, FP, c.in_data)
    c.created.add(dst.name)
