"""Checked rent reads and atomic, fixed-space PDA creation through System."""

import ast
from .language import check
from .sbpf import FP


def read_rate(c):
    """Load the current rate in r2. The caller owns the scratch slot."""
    rent = c.reserve(24)
    c.pointer(1, FP, rent)
    c.emit(0x85, imm=0xBF7188F6, text="call sol_get_rent_sysvar")
    c.check("!=", 0, 0, 13)
    # The same unit multiplier constraint as the explicit rentvar form.
    c.load(2, FP, rent + 8)
    c.const(3, 0x3ff0000000000000)
    c.check("!=", 2, 3, 4 << 32, reg=True)
    c.load(2, FP, rent)
    # A zero-funded account can disappear even after a successful System CPI.
    c.check("==", 2, 0, 4 << 32)
    return rent


def rent_minimum(c, space):
    """Return the scratch slot and emit the checked minimum in r2."""
    span = space + 128
    rent = read_rate(c)
    c.const(3, ((1 << 64) - 1) // span)
    c.check(">", 2, 3, 24 << 32, reg=True)
    c.alu("*", 2, span)
    return rent


def dynamic_minimum(c):
    """Consume space in r2 once, restoring the instruction pointer after the syscall."""
    saved = c.frame
    slot = c.reserve(8)
    maximum = (1 << 64) - 1
    c.const(3, maximum - 128)
    c.check(">", 2, 3, 24 << 32, reg=True)
    c.alu("+", 2, 128)
    c.store(FP, slot, 2)
    read_rate(c)
    c.load(3, FP, slot)
    c.const(4, maximum)
    c.alu("/", 4, 3, reg=True)  # checked span is at least 128
    c.check(">", 2, 4, 24 << 32, reg=True)
    c.alu("*", 2, 3, reg=True)
    if c.reg_input:
        c.load(0, FP, c.in_data)
    c.frame = saved


def create(c, node):
    check(c.typed_integers and not c.blocks and not c.loops, "create_pda must be unconditional")
    check(
        isinstance(node, ast.Call)
        and not node.keywords
        and isinstance(node.func, ast.Name) and node.func.id == "create_pda"
        and len(node.args) in (3, 4)
        and all(isinstance(n, ast.Name) for n in node.args),
        "expected payer, PDA, system and optional rent",
    )
    payer, dst, system = (c.account(n.id) for n in node.args[:3])
    rent = c.account(node.args[3].id) if len(node.args) == 4 else None
    check(
        "signer" in payer.flags and "mut" in payer.flags and payer != dst,
        "expected writable signer payer",
    )
    check(system.target == bytes(32) and (rent is None or rent.flags == {"rentvar"}), "pin System and Rent")
    check(
        dst.flags == {"fresh", "mut"} and dst.name in c.signed and dst.name not in c.created,
        "expected uninitialized local PDA",
    )
    size = dst.size
    check(size is not None and 0 < size <= 10240, "invalid space")
    # Space and owner are compiler constants. The ABI guarantees fresh accounts
    # have no data. The CPI must see that original length, not the final layout.
    saved = c.frame
    if rent is None:
        amount = "__rbi_pda_minimum"
        check(amount not in c.locals and amount not in c.pinned and amount not in c.p.inputs,
              "reserved PDA minimum")
        slot = rent_minimum(c, size)
        c.store(FP, slot, 2)
        c.locals[amount] = (slot, False)
    else:
        c.load(2, c.base(rent), 88)
        c.check("==", 2, 0, 4 << 32)
        amount = f"{size + 128} * {rent.name}.per_byte"
    expr = f"invoke({system.name}, [write_sign({payer.name}),write_sign({dst.name})], [u8(0),u8(0),u8(0),u8(0),u64({amount}),u64({size}),pubkey(program_id())])"
    dst.size = None
    try:
        c.invoke(ast.parse(expr, mode="eval").body)
    finally:
        dst.size = size
        if rent is None:
            del c.locals[amount]
            c.frame = saved
    c.load(2, c.base(dst), 80)
    c.check("!=", 2, size, 6)
    c.load(4, FP, c.pid)
    c.compare_keys((c.base(dst), 40), (4, 0), c.error(9))
    if c.reg_input:
        c.load(0, FP, c.in_data)
    c.created.add(dst.name)
