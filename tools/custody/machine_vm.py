"""Bounded handler execution. Unsupported instructions and unknown loads fail closed."""
import z3 as z

from rb.checks.promise_vm import ARITH, BRANCH, CLOCK_SYSVAR, READ, WRITE, scalar
from rb.sbpf import FIND_PDA, INVOKE
from tools.custody.machine_abi import add, put, read, word
from tools.custody.proof_model import check


RENT = 0xbf7188f6


def syscall(abi, call, pc, r, mem, history):
    """Model successful calls only. Return the observed instruction and transfer quantity."""
    value = None
    if call == FIND_PDA:
        kind = "state" if "state" not in history else "custody"
        abi.derive(r, mem, kind)
    elif call in (CLOCK_SYSVAR, RENT):
        check(r[1][0] == "stack", "sysvar output must be private")
        if call == CLOCK_SYSVAR:
            kind = "clock"
            put(mem, r[1], 0, abi.slot)
            for i in range(1, 5):
                put(mem, r[1], 8*i, z.FreshConst(z.BitVecSort(64)))
        else:
            kind = "rent"
            put(mem, r[1], 0, abi.rate)
            put(mem, r[1], 8, 0x3ff0000000000000)
            put(mem, r[1], 16, z.FreshConst(z.BitVecSort(64)))
    elif call == INVOKE:
        kind = ("create" if abi.tag == 0 and "create" not in history else
                "close" if "transfer" in history else "transfer")
        value = abi.invoke(r, mem, kind)
        if kind == "close":
            # Abstract the successful token-account close credit. The final
            # program-owned state refund must work for any resulting balance.
            put(mem, abi.base["maker"], 72, abi.credit)
    else:
        raise ValueError(f"unknown syscall {call:#x} at {pc}")
    for i in range(1, 6):
        r.pop(i, None)
    r[0] = word(0)
    return kind, value


def execute(abi, code, entry, end):
    events, exits, cuts, guards = [], [], [], {}
    pending = [(entry, abi.regs.copy(), abi.initial.copy(), z.BoolVal(True), ())]
    visited = set()
    steps = 0
    while pending:
        pc, r, mem, path, history = pending.pop()
        while True:
            steps += 1
            check(entry <= pc < end and steps <= 20000, "handler bounds or execution budget")
            visited.add(pc)
            op, ds, off, imm = code[pc]
            d, s, base = ds & 15, ds >> 4, op & ~8
            site = pc
            pc += 1
            check(d <= 10 and s <= 10, "bad register")
            if op == 0x95:
                check(ds == off == imm == 0, "bad exit")
                exits.append((path, scalar(r[0]), history, mem))
                break
            if op == 0x85:
                check(ds == off == 0, "unexpected call")
                kind, value = syscall(abi, imm & 0xffffffff, site, r, mem, history)
                events.append((site, kind, path, value, history))
                history += (kind,)
                continue
            if op == 5 or base in BRANCH:
                check(off >= 0 and pc + off < end, "nonlocal or backward branch")
                if op == 5:
                    check(ds == imm == 0, "bad jump")
                    pc += off
                    continue
                left = scalar(r[d])
                right = scalar(r[s]) if op & 8 else word(imm)
                check((imm == 0 if op & 8 else s == 0), "bad branch encoding")
                condition = BRANCH[base](left, right)
                if op in (0x15, 0x55) and imm == 1:
                    for flag in ("maker.signer", "state.writable"):
                        if left.eq(abi.before[flag]):
                            guards[flag] = site
                # Stop just the pre-expiry arm at the actual clock/deadline
                # comparison. Do not assume a result for the wide divider.
                if abi.linear and ((left.eq(abi.slot) and right.eq(abi.before["until"])) or
                                   (right.eq(abi.slot) and left.eq(abi.before["until"]))):
                    early = z.ULT(abi.slot, abi.before["until"])
                    yes = z.simplify(condition == early)
                    check(z.is_true(yes) or z.is_false(yes), "unrecognized vesting split")
                    cuts.append((site, z.And(path, early), history))
                    path = z.And(path, z.Not(early))
                    if z.is_false(yes):
                        pc += off
                    continue
                condition = z.simplify(condition)
                if z.is_true(condition):
                    pc += off
                elif not z.is_false(condition):
                    pending.append((pc + off, r.copy(), mem.copy(), z.And(path, condition), history))
                    path = z.And(path, z.Not(condition))
                continue
            if op in WRITE or op in (0x72, 0x7a):
                if op in WRITE:
                    size, val = WRITE[op], r[s]
                    check(imm == 0, "bad register store")
                else:
                    check(s == 0, "bad immediate store")
                    size, val = (1 if op == 0x72 else 8), word(imm)
                ptr = add(r[d], off)
                if ptr[0] == "input":
                    state = abi.base["state"][1]
                    closing = "close" in history
                    check(not isinstance(val, tuple) and
                          ((state + (40 if closing else 88) <= ptr[1] <= state + 88 + abi.space - size
                            and (abi.tag or "create" in history)) or
                           (closing and ptr == add(abi.base["maker"], 72) and size == 8)),
                          "write outside state or refund")
                put(mem, ptr, 0, val, size)
                continue
            check(d != 10, "write to stack base")
            if op in READ:
                check(imm == 0, "bad load encoding")
                r[d] = read(mem, r[s], off, READ[op])
                continue
            check(off == 0, "unexpected ALU offset")
            if op == 0xbf and imm == 0:
                r[d] = r[s]
            elif op == 0xb7 and s == 0:
                r[d] = word(imm)
            elif op == 0x18 and s == 0:
                check(pc < end and code[pc][:3] == (0, 0, 0), "bad wide literal")
                r[d] = word((imm & 0xffffffff) | (code[pc][3] << 32))
                pc += 1
            elif op == 0xbc and d == s and imm == 0:
                r[d] = z.ZeroExt(32, z.Extract(31, 0, scalar(r[d])))
            elif op in (0x67, 0x77) and not s and 0 <= imm < 64:
                x = scalar(r[d])
                r[d] = z.simplify(x << imm if op == 0x67 else z.LShR(x, imm))
            elif base in ARITH and base not in (0x37, 0x97):
                check((imm == 0 if op & 8 else s == 0), "bad ALU encoding")
                arg = scalar(r[s]) if op & 8 else word(imm)
                if isinstance(r[d], tuple):
                    delta = z.simplify(arg)
                    check(base in (7, 0x17) and z.is_bv_value(delta) and
                          -(1 << 31) <= delta.as_signed_long() < 1 << 31, "unexpected pointer arithmetic")
                    r[d] = add(r[d], delta.as_signed_long() * (1 if base == 7 else -1))
                else:
                    r[d] = z.simplify(ARITH[base](scalar(r[d]), arg))
            else:
                raise ValueError(f"unsupported opcode {op:#x} at PC {site}")
    return events, exits, cuts, guards, len(visited)
