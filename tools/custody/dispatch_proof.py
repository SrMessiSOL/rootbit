"""Check routing in the two exact compact-scan ELFs, stopping at each handler."""
from hashlib import sha256
from struct import iter_unpack, pack_into

import z3 as z

from rb.sbpf import elf


# (opcode, packed src/dst, displacement, immediate). Only PC 2 relocates.
SCAN = [
    (0xbf, 0x13, 0, 0), (0x79, 0x32, 0, 0), None, (0x07, 3, 0, 8),
    (0xbf, 0x25, 0, 0), (0x15, 5, 10, 0), (0x71, 0x34, 0, 0), (0x15, 4, 2, 255),
    (0x07, 3, 0, 8), (0x05, 0, 4, 0), (0x79, 0x34, 80, 0), (0x07, 4, 0, 10343),
    (0x57, 4, 0, -8), (0x0f, 0x43, 0, 0), (0x17, 5, 0, 1), (0x55, 5, -10, 0),
]
DATA = len(SCAN)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def inspect(binary, layout, expected, shared, *, negative=False):
    require(isinstance(binary, bytes) and len(binary) % 8 == 0 and binary == elf(binary[120:]),
            "expected a canonical standalone ELF")
    labels = ["dispatch", *(f"handler {i+1}" for i in range(len(expected))), "shared", "native"]
    require([row[0] for row in layout] == labels, "unexpected linked layout")
    pc = 0
    for name, start, stop in layout:
        require(start == pc and stop >= start + int(name.startswith("handler ")), "invalid section span")
        pc = stop
    require(120 + 8 * pc == len(binary), "layout does not cover this image")
    end = layout[0][2]
    require(end == DATA + 6 + (3 if shared else 4) * len(expected), "unexpected dispatcher size")
    code = list(iter_unpack("<BBhi", binary[120:120+8*end]))
    arity_error, bad = end - 4, end - 2
    prefix = SCAN.copy()
    prefix[2] = (0x25, 2, arity_error - 3, 255)
    require(code[:DATA] == prefix, "changed account scan or relocated overflow target")
    require(code[arity_error:] == [(0xb7, 0, 0, 1), (0x95, 0, 0, 0),
                                   (0xb7, 0, 0, 8), (0x95, 0, 0, 0)], "unexpected rejection exits")
    require(code[DATA] == (0x79, 0x35, 0, 0) and code[DATA+2] == (0x71, 0x34, 8, 0),
            "wrong width or selector load")
    require(code[DATA+1][:3] == (0x55 if shared else 0x15, 5, bad - DATA - 2), "wrong initial branch")

    # Symbolic reachability in PC order. After the two pinned loads, only
    # forward branches are allowed, so no handler path can clobber r1..r5.
    count, width = z.BitVecs("arity width", 64)
    tag = z.BitVec("tag", 8)
    regs = {2: count, 4: z.ZeroExt(56, tag), 5: width}
    entries = {t: layout[i+1][1] for i, t in enumerate(sorted(expected))}
    stops = {arity_error, bad, *entries.values()}
    overflow = z.UGT(count, code[2][3])
    reach = {DATA + 1: z.Not(overflow), arity_error: overflow}

    def edge(target, guard):
        require(pc < target and (target < arity_error or target in stops), f"bad target at PC {pc}")
        reach[target] = z.Or(reach.get(target, False), guard)

    for pc in range(DATA + 1, arity_error):
        op, reg, off, imm = code[pc]
        path = reach[pc]
        if pc == DATA + 2:
            unsafe = z.And(path, width == 0)
            edge(pc + 1, path)
        elif op == 0x05 and reg == imm == 0:
            edge(pc + 1 + off, path)
        else:
            require(op in (0x15, 0x55) and reg in regs, f"unsupported selector instruction at PC {pc}")
            test = regs[reg] == imm if op == 0x15 else regs[reg] != imm
            edge(pc + 1 + off, z.And(path, test))
            edge(pc + 1, z.And(path, z.Not(test)))

    valid = z.Or(*[z.And(tag == t, width == n) for t, (_, n) in expected.items()])
    selected = {t: z.And(tag == t, width == n, count == k) for t, (k, n) in expected.items()}
    mismatch = [unsafe, reach[bad] != z.And(z.Not(overflow), z.Not(valid)),
                reach[arity_error] != z.Or(overflow, z.And(valid, z.Not(z.Or(*selected.values()))))]
    mismatch.extend(reach.get(entries[t], False) != result for t, result in selected.items())
    solver = z.SolverFor("QF_BV")
    solver.set(timeout=5000)
    solver.add(z.Or(*mismatch))
    digest = sha256(binary).hexdigest()
    if negative:
        require(solver.check(unsafe) == z.sat, "mutated width guard lacks a concrete witness")
        return dict(status="refuted", elf_sha256=digest, pc=DATA+1, changed_immediate=0,
                    unsafe_tag_read=True, width=0, arity=solver.model().eval(count).as_long())
    require(solver.check() == z.unsat, "selector safety or exact routing unproved")
    return dict(status="proved", elf_sha256=digest, dispatch_slots=end, handler_pcs=entries,
                arity_error_pc=arity_error, data_error_pc=bad)


def prove_dispatch(old: bytes, image: bytes, past: list, current: list,
                   expected: dict[int, tuple[int, int]]) -> dict:
    require(expected and len({n for _, n in expected.values()}) == 1 and
            all(type(t) is type(k) is type(n) is int and 0 <= t <= 255 and 0 <= k <= 255 and 0 < n < 2**31
                for t, (k, n) in expected.items()), "expected exact selectors with one positive width")
    baseline = inspect(old, past, expected, False)
    candidate = inspect(image, current, expected, True)
    shift = len(expected)
    require(all((a-shift, b-shift) == (c, d) for (_, a, b), (_, c, d) in zip(past[1:], current[1:]))
            and old[120+past[0][2]*8:] == image[120+current[0][2]*8:], "changed handler or shared code")
    mutant = bytearray(image)
    pack_into("<i", mutant, 120 + 8 * (DATA + 1) + 4, 0)
    control = inspect(bytes(mutant), current, expected, True, negative=True)
    return dict(status="proved", solver=z.get_version_string(), baseline=baseline, candidate=candidate,
                negative_control=control, data_pc=DATA, slots_saved=shift,
                scope="Identical compact scan modulo the >255 edge to error 1. Assumes a valid length pointer "
                      "after the scan. All u64 lengths and u8 selectors, exact rejection 8 before arity 1, "
                      "safe tag loads and handler entries with r1..r3 unchanged, r4 tag and r5 width. "
                      "Excludes scan memory safety and handler execution.")
