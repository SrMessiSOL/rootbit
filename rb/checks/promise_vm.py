"""Forward execution of a linked one-account ELF with relocatable ABI pointers."""
import z3 as z

from rb.branches import _fixed_abi, compare, math, word
from rb.language import check
from rb.sbpf import ALU, JUMPS, LOAD, STORE


READ = {v: k for k, v in LOAD.items()}
WRITE = {v: k for k, v in STORE.items()}
BRANCH = {v: compare[k] for k, v in JUMPS.items()}
ARITH = {v: math[k] for k, v in ALU.items()}


def entry(program, image):
    """Use a valid serialized layout, varying privileges independently of declarations."""
    check(len(program.accounts) == 1 and next(iter(program.accounts.values())).flags == {"signer", "mut", "owned"},
          "expected one signer mut owned account")
    code, memory, env, _, fields = _fixed_abi(program, image)
    memory[1, 8, 1] = word(255)
    permissions = {}
    for offset, name in ((9, "signer"), (10, "writable")):
        flag = z.FreshConst(z.BitVecSort(1))
        memory[1, offset, 1] = z.ZeroExt(63, flag)
        permissions[name] = flag == 1
    keys = []
    for offset in range(48, 80, 8):
        owner = z.FreshConst(z.BitVecSort(64))
        keys.append(owner == memory[1, offset, 8])
        memory[1, offset, 8] = owner
    permissions["owned"] = z.And(*keys)
    return code, memory, env, fields, permissions


def address(pointer, offset, width):
    check(isinstance(pointer, tuple), "expected a known memory base")
    kind, start = pointer
    return kind, start + offset, width


def scalar(x):
    check(z.is_bv(x) and x.size() == 64, "expected a scalar register")
    return x


def branch_condition(base, left, right):
    # Division already restricts its path to nonzero divisors. A floor
    # quotient is zero exactly when the dividend is below the divisor.
    if (left.decl().kind() == z.Z3_OP_BUDIV and z.is_bv_value(right)
            and right.as_long() == 0):
        x, y = left.children()
        if base in (JUMPS["=="], JUMPS["<="]):
            return z.ULT(x, y)
        if base in (JUMPS["!="], JUMPS[">"]):
            return z.UGE(x, y)
    return BRANCH[base](left, right)


def execute(code, memory, fields):
    """Paths are disjoint. Return the actual exit word and full state on each one."""
    regs = {i: z.FreshConst(z.BitVecSort(64)) for i in range(10)}
    regs.update({1: (1, 0), 10: (10, 0)})
    pending = [(0, regs, memory.copy(), z.BoolVal(True))]
    visits = 0
    while pending:
        pc, regs, mem, guard = pending.pop()
        while True:
            visits += 1
            check(0 <= pc < len(code) and visits <= 20000, "unsupported or excessive paths")
            op, pair, off, imm = code[pc]
            pc += 1
            dst, src = pair & 15, pair >> 4
            base = op & ~8
            check(dst <= 10 and src <= 10, "invalid register")
            if op == 0x95:
                yield guard, scalar(regs[0]), mem
                break
            if op == 5 or base in BRANCH:
                check(0 <= off and pc + off < len(code), "expected a forward jump")
                if op == 5:
                    pc += off
                    continue
                right = scalar(regs[src]) if op & 8 else word(imm)
                take = z.simplify(branch_condition(base, scalar(regs[dst]), right))
                if z.is_true(take):
                    pc += off
                elif not z.is_false(take):
                    pending.append((pc + off, regs.copy(), mem.copy(), z.And(guard, take)))
                    guard = z.And(guard, z.Not(take))
                continue
            if op in WRITE or op == 0x7a:
                size = 8 if op == 0x7a else WRITE[op]
                loc = address(regs[dst], off, size)
                value = word(imm) if op == 0x7a else regs[src]
                if loc in fields:
                    mem[loc] = scalar(value) & word((1 << (size * 8)) - 1)
                else:
                    check(loc[0] == 10 and loc[1] in range(-4096, 0, 8) and size == 8,
                          "write outside fields or private stack")
                    mem[loc] = value
                continue
            check(dst != 10, "modified stack base")
            if op in READ:
                loc = address(regs[src], off, READ[op])
                check(loc in mem, "unsupported or uninitialized load")
                regs[dst] = mem[loc]
            elif op == 0xbf:
                regs[dst] = regs[src]
            elif op == 0xbc:
                check(dst == src and off == imm == 0, "invalid self MOV32")
                regs[dst] = z.ZeroExt(32, z.Extract(31, 0, scalar(regs[dst])))
            elif op == 0xb7:
                regs[dst] = word(imm)
            elif op == 0x18:
                check(pc < len(code) and code[pc][:3] == (0, 0, 0), "invalid wide immediate")
                regs[dst] = word((imm & 0xffffffff) + (code[pc][3] << 32))
                pc += 1
            elif op in (0x07, 0x17) and isinstance(regs[dst], tuple):
                kind, start = regs[dst]
                regs[dst] = kind, start + (imm if op == 0x07 else -imm)
            elif op in (0x67, 0x77):
                check(0 <= imm < 64, "unsupported shift")
                value = scalar(regs[dst])
                regs[dst] = z.LShR(value, imm) if op == 0x77 else value << imm
            elif base in ARITH:
                other = scalar(regs[src]) if op & 8 else word(imm)
                if base in (ALU["/"], ALU["%"]):
                    # Coverage must prove that no reachable execution traps.
                    guard = z.And(guard, other != 0)
                result = ARITH[base](scalar(regs[dst]), other)
                regs[dst] = result if base == ALU["/"] else z.simplify(result)
            else:
                raise ValueError(f"unsupported instruction {op:#x}")
