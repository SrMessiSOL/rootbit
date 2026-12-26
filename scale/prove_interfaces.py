"""Prove bounded ABI fragments against independent symbolic predicates."""

import sys, struct
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import z3 as z
from rb import interfaces
from rb.sbpf import Assembler
from rb.language import address, SPL, SPL22
from types import SimpleNamespace


def prove(kind, limit, mode):
    c = Assembler()
    c.p = SimpleNamespace(remaining=("items", limit, mode))
    if kind == "count":
        interfaces.count(c, 9, limit)
    elif kind == "tail":
        c.extra = c.reserve(8)
        interfaces.tail(c, limit)
    else:
        interfaces.program(c)
    code = c.link()[0]
    regs = [None] * 11
    n = z.BitVec("count", 64)
    regs[1] = z.BitVecVal(0, 64)
    regs[2] = n
    regs[10] = z.BitVecVal(0, 64)
    mem = {-8: n}
    words = [z.BitVec("key%d" % i, 64) for i in range(4)]
    dup = [z.BitVec("tag%d" % i, 64) for i in range(limit)]
    flags = [z.BitVec("flag%d" % i, 64) for i in range(limit)]
    sizes = [z.BitVec("size%d" % i, 64) for i in range(limit)]
    assumptions = []
    if kind == "count":
        want = z.And(z.UGE(n, 9), z.ULE(n, 9 + limit))
    elif kind == "tail":
        assumptions = [z.ULE(n, limit)] + [z.ULE(x, 10 * 1024 * 1024) for x in sizes]
        want = z.And(
            *[
                z.Implies(
                    z.UGT(n, i),
                    z.And(dup[i] & 255 == 255, flags[i] & 255 == 1 if mode != "readonly" else True),
                )
                for i in range(limit)
            ]
        )
    else:
        want = z.Or(
            *[
                z.And(
                    *[
                        x == int.from_bytes(address(k)[8 * i : 8 * i + 8], "little")
                        for i, x in enumerate(words)
                    ]
                )
                for k in [SPL, SPL22]
            ]
        )
    paths = []

    def walk(pc, r, stack, guard, i):
        while True:
            op, ds, off, imm = struct.unpack_from("<BBhi", code, 8 * pc)
            dst, src = ds & 15, ds >> 4
            pc += 1
            if op == 0x95:
                ok = r[0] == 0
                extra = True
                if kind == "count":
                    extra = stack.get(-8) == n - 9
                if kind == "tail":
                    extra = z.And(n == i, r[1] == sum(10336 + ((v + 7) & -8) for v in sizes[:i]))
                if kind == "tail" and z.is_true(z.simplify(ok)):
                    assert z.is_true(
                        z.simplify(r[1] - sum((v + 10343) & -8 for v in sizes[:i]) == 0, som=True)
                    )
                    extra = n == i
                paths.append((guard, ok, extra))
                break
            if op == 0x18:
                high = struct.unpack_from("<I", code, 8 * pc + 4)[0]
                r[dst] = z.BitVecVal((high << 32) | (imm & 0xFFFFFFFF), 64)
                pc += 1
            elif op == 0xB7:
                r[dst] = z.BitVecVal(imm, 64)
            elif op == 0xBF:
                r[dst] = r[src]
            elif op == 0x7B:
                assert dst == 10
                stack[off] = r[src]
            elif op in (0x71, 0x79):
                if src == 10:
                    r[dst] = stack[off]
                elif kind == "program":
                    assert src == 1 and off in (8, 16, 24, 32) and op == 0x79
                    r[dst] = words[off // 8 - 1]
                else:
                    assert src == 1 and i < limit
                    if op == 0x71 and off == 0:
                        r[dst] = dup[i] & 255
                    elif op == 0x71 and off == {"signers": 1, "writable": 2}.get(mode):
                        r[dst] = flags[i] & 255
                    else:
                        assert off == 80 and op == 0x79
                        r[dst] = sizes[i]
            elif op == 7:
                r[dst] += imm
            elif op == 0x17:
                r[dst] -= imm
            elif op == 0x57:
                r[dst] &= imm
            elif op == 15:
                r[dst] += r[src]
                if dst == 1:
                    assert src == 2
                    expected = (sizes[i] + 10343) & -8
                    assert z.is_true(z.simplify(r[src] == expected))
                    if i == 0:
                        align = z.Solver()
                        align.add(expected != 10336 + ((sizes[i] + 7) & -8))
                        assert align.check() == z.unsat
                    i += 1
            elif op == 5:
                pc += off
            else:
                assert off >= 0
                rhs = r[src] if op & 8 else z.BitVecVal(imm, 64)
                cond = {
                    0x15: lambda a, b: a == b,
                    0x55: lambda a, b: a != b,
                    0xA5: z.ULT,
                    0x25: z.UGT,
                }[op & 0xF7](r[dst], rhs)
                walk(pc + off, r.copy(), stack.copy(), z.And(guard, cond), i)
                guard = z.And(guard, z.Not(cond))

    walk(0, regs, mem, z.BoolVal(True), 0)
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(
        *assumptions,
        z.Or(*[z.And(g, z.Or(z.Xor(want, o), z.And(o, z.Not(extra)))) for g, o, extra in paths]),
    )
    assert solver.check() == z.unsat, (kind, limit, mode, solver)


for cap in range(1, 17):
    print(cap, flush=True)
    prove("count", cap, None)
    for mode in ["readonly", "writable", "signers"]:
        prove("tail", cap, mode)
prove("program", 0, None)
print("65 fragment checks")
