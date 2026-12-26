"""Check the local memory frame of each dynamic write in a standalone Rootbit ELF."""

import argparse
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from struct import iter_unpack, unpack_from
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rb import ir
from rb.compiler import Compiler
from rb.language import Program, expression
from rb.project import source

BRANCHES = (0x05, 0x15, 0x1d, 0x55, 0x5d, 0x25, 0x2d, 0x35, 0x3d,
            0xa5, 0xad, 0xb5, 0xbd)


def require(ok, message):
    if not ok:
        raise ValueError(message)


@lru_cache(maxsize=256)
def prove_frame(kind, header, threshold, subtract, displacement):
    """Check a machine template once per distinct set of decoded constants."""
    import z3 as z

    # Unsigned registers lifted into integers. Prove each live address and
    # subtraction fits, before relying on ordinary integer arithmetic.
    limit = 1 << 64
    base, length, offset, witness = z.Ints("base length offset witness")
    memory = z.Array("pre", z.IntSort(), z.BitVecSort(8))
    word = z.BitVec("word", 64)
    first = base + 88 + header
    end = base + 88 + length
    domain = z.And(base >= 0, length >= header, end < limit,
                   offset >= 0, offset < limit)
    if kind == "word":
        # The second comparison runs only after the first guard passed.
        takes_first = length >= threshold
        writes = z.And(takes_first, offset <= length - subtract)
        within = offset + 8 <= length - header
        start = base + offset + displacement
        stop = start + 8
        after = memory
        for i in range(8):
            after = z.Store(after, start+i, z.Extract(8*i+7, 8*i, word))
        readback = z.Concat(*(after[first+offset+i] for i in reversed(range(8))))
        payload = z.And(start == first + offset, readback == word)
        safe = z.And(z.Implies(takes_first, length >= subtract),
                     z.Implies(writes, base + offset < limit))
    else:
        require(kind == "clear", "unknown frame kind")
        writes = length != threshold
        within = length > header
        start = base + displacement
        stop = start + length - subtract
        # Contract of a successful sol_memset_ with value zero.
        after = z.Lambda(witness, z.If(z.And(witness >= start, witness < stop),
                                       z.BitVecVal(0, 8), memory[witness]))
        payload = z.And(start == first, stop == end,
                        z.Implies(z.And(first <= witness, witness < end),
                                  after[witness] == 0))
        safe = z.Implies(writes, length >= subtract)

    frame = z.Implies(z.Or(witness < start, witness >= stop),
                      after[witness] == memory[witness])
    allowed = z.And(first <= start, start < stop, stop <= end, frame, payload)
    theorem = z.And(writes == within, safe, z.Implies(writes, allowed))
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(domain)
    for case in (writes, z.Not(writes)):
        require(solver.check(case) == z.sat, "missing write or no-write witness")
    result = solver.check(z.Not(theorem))
    if result != z.unsat:
        why = solver.model() if result == z.sat else solver.reason_unknown()
        raise ValueError(f"unproved {kind} frame for header {header} ({why})")


def target(words):
    if words[0] == "__rbi_zero_tail":
        return "clear", words[1]
    if ir.is_tail_store(words):
        lhs = expression(words[:words.index("=")])
        return "word", lhs.args[0].args[0].id
    return None


class TracedCompiler(Compiler):
    """Use existing section remapping to retain PCs across load forwarding."""

    recording = False

    def boundary(self):
        self.sections.append(("frame boundary", len(self.insns)))

    def statement(self, words):
        site = target(words)
        if site is None:
            return super().statement(words)
        self.ranges.append((self.body_index, site, len(self.sections)))
        self.boundary()
        self.recording = site[0] == "word"
        super().statement(words)
        self.recording = False
        self.boundary()

    def value(self, *args, **kwargs):
        if not self.recording:
            return super().value(*args, **kwargs)
        self.recording = False
        self.boundary()
        result = super().value(*args, **kwargs)
        self.boundary()
        self.recording = True
        return result


def decode(image):
    # Single executable PT_LOAD segment of the standalone sBPFv3 writer.
    require(len(image) >= 120 and image[:6] == b"\x7fELF\x02\x01"
            and unpack_from("<HH", image, 16) == (3, 247)
            and unpack_from("<QQ", image, 24) == (1 << 32, 64)
            and unpack_from("<IHHH", image, 48) == (3, 64, 56, 1)
            and unpack_from("<IIQQQQQ", image, 64) ==
            (1, 1, 120, 1 << 32, 1 << 32, len(image)-120, len(image)-120)
            and len(image) % 8 == 0, "unsupported standalone ELF")
    return [(op, regs & 15, regs >> 4, off, imm)
            for op, regs, off, imm in iter_unpack("<BBhi", image[120:])]


def instruction(code, pc, op, dst=0, src=0, off=0, imm=0):
    """Match actual linked bytes. A None operand gets checked separately."""
    expected = (op, dst, src, off, imm)
    require(0 <= pc < len(code) and all(y is None or x == y
            for x, y in zip(code[pc], expected)), f"unexpected instruction at PC {pc}")
    return code[pc]


def account_base(code, pc, account):
    if account.reg is not None:
        require(6 <= account.reg <= 9, "invalid account register")
        return account.reg, pc
    require(account.slot is not None, "missing account pointer")
    instruction(code, pc, 0x79, 5, 10, account.slot)
    return 5, pc + 1


def bounds_exit(code, pc):
    fail = pc + 1 + code[pc][3]
    instruction(code, fail, 0xb7, imm=13)
    instruction(code, fail+1, 0x95)


def clear_site(code, account, pcs, compiler):
    start, end = pcs
    reg, i = account_base(code, start, account)
    instruction(code, i, 0x79, 3, reg, 80)
    _, _, _, jump, threshold = instruction(code, i+1, 0x15, 3, off=None, imm=None)
    require(i+2+jump == end, "empty clear must skip the call")
    subtract = instruction(code, i+2, 0x17, 3, imm=None)[4]
    instruction(code, i+3, 0xbf, 1, reg)
    displacement = instruction(code, i+4, 0x07, 1, imm=None)[4]
    instruction(code, i+5, 0xb7, 2)
    instruction(code, i+6, 0x85, imm=0x3770fb22)
    if end == i+8:
        instruction(code, i+7, 0x79, 0, 10, compiler.in_data)
    else:
        require(end == i+7, "unexpected clear length")
    prove_frame("clear", account.minimum, threshold, subtract, displacement)
    return i+6


def scalar(code, lo, hi, protected):
    # The scalar's result is arbitrary. Disallow account writes, calls or
    # clobbers of the spill that carries the checked address across the RHS.
    preserves_r4 = True
    pc = lo
    while pc < hi:
        op, dst, _, off, _ = code[pc]
        if op in (0x73, 0x6b, 0x63, 0x7b):
            size = {0x73: 1, 0x6b: 2, 0x63: 4, 0x7b: 8}[op]
            require(dst == 10 and -4096 <= off <= -size and
                    all(off+size <= slot or slot+8 <= off for slot in protected),
                    f"unexpected scalar store at PC {pc}")
        elif op in BRANCHES:
            fail = pc+1+off
            if lo <= fail < hi:
                require(code[fail][0] != 0, "jump into scalar immediate")
            elif fail != hi:
                status = instruction(code, fail, 0xb7, imm=None)[4]
                require(status != 0, "unexpected scalar escape")
                instruction(code, fail+1, 0x95)
        else:
            require(op in (0x79, 0x71, 0x69, 0x61, 0xb7, 0xbf, 0x18)
                    or op & 0xf7 in (0x07, 0x17, 0x27, 0x37, 0x47, 0x57, 0x97, 0xa7),
                    f"unsupported scalar at PC {pc}")
            require(dst < 6, f"unexpected scalar register at PC {pc}")
            preserves_r4 &= dst != 4
            if op == 0x18:
                pc += 1
                require(pc < hi, "truncated scalar constant")
                instruction(code, pc, 0, imm=None)
        pc += 1
    return preserves_r4


def word_site(code, account, pcs, protected):
    start, arg, guard, rhs, reload_pc, end = pcs
    require(start == arg, "unexpected store prologue")
    scalar(code, arg, guard, protected)
    reg, i = account_base(code, guard, account)
    instruction(code, i, 0x79, 3, reg, 80)
    threshold = instruction(code, i+1, 0xa5, 3, off=None, imm=None)[4]
    bounds_exit(code, i+1)
    subtract = instruction(code, i+2, 0x17, 3, imm=None)[4]
    instruction(code, i+3, 0x2d, 2, 3, off=None)
    bounds_exit(code, i+3)
    # A spilled base may already be live in r5 after load forwarding.
    if account.reg is None and code[i+4][0] == 0x79:
        reg, j = account_base(code, i+4, account)
    else:
        j = i+4
    instruction(code, j, 0xbf, 4, reg)
    instruction(code, j+1, 0x0f, 4, 2)
    saved = instruction(code, j+2, 0x7b, 10, 4, off=None)[3]
    require(-4096 <= saved <= -8 and saved % 8 == 0 and saved not in protected
            and j+3 == rhs, "invalid pointer spill")
    preserved = scalar(code, rhs, reload_pc, protected | {saved})
    if reload_pc == end-2:
        instruction(code, reload_pc, 0x79, 4, 10, saved)
    else:
        require(reload_pc == end-1 and preserved, "lost checked pointer")
    displacement = instruction(code, end-1, 0x7b, 4, 2, off=None)[3]
    prove_frame("word", account.minimum, threshold, subtract, displacement)
    return end-1


def check_writes(text, optimize=True):
    blob = ir.encode(text)
    program = Program(blob)
    expected = [(idx, site) for idx, (_, row) in enumerate(program.body)
                if (site := target(row)) is not None]
    require(expected, "no dynamic writes")
    compiler = TracedCompiler(program, optimize)
    compiler.ranges = []
    image, _ = compiler.build()
    code = decode(image)
    sites = inspect_sites(compiler, expected, code, entrances(code))
    return dict(scope="standalone dynamic write frames", optimized=optimize,
                ir_sha256=sha256(blob).hexdigest(), elf_sha256=sha256(image).hexdigest(),
                sites=sites)


def entrances(code):
    """Collect every direct edge in the whole image, including relative calls."""
    incoming = {}
    for pc, (op, _, src, off, imm) in enumerate(code):
        if op in BRANCHES:
            dest = pc + 1 + off
        elif op == 0x85 and src == 1:
            dest = pc + 1 + imm
        else:
            if op & 7 in (5, 6):
                require(op in (0x85, 0x95) and src == 0, f"unsupported control flow at PC {pc}")
            continue
        require(0 <= dest < len(code) and code[dest][0] != 0, f"invalid target at PC {pc}")
        incoming.setdefault(dest, []).append(pc)
    return incoming


def inspect_sites(compiler, expected, code, incoming, *, start=0, size=None, retained=None):
    """Apply the same local obligations to standalone or relocated instructions."""
    require([(i, site) for i, site, _ in compiler.ranges] == expected,
            "missing or reordered dynamic write")
    program = compiler.p
    limit = len(code) if size is None else start + size
    require(0 <= start < limit <= len(code), "invalid handler range")
    protected = {a.slot for a in program.accounts.values() if a.slot is not None}
    protected.update((compiler.in_data, compiler.pid))
    sites = []
    previous = start
    for index, (kind, name), marker in compiler.ranges:
        account = program.accounts[name]
        require({"owned", "mut"} <= account.flags and not account.alias and
                account.flags.intersection({"prefix", "grow"}) and
                0 < account.minimum <= 32767-88, "unsupported account layout")
        count = 6 if kind == "word" else 2
        section = compiler.sections[marker:marker+count]
        pcs = [pc for label, pc in section if label == "frame boundary"]
        require(len(pcs) == count and pcs == sorted(pcs) and 0 <= pcs[0] < pcs[-1],
                "unexpected statement boundaries")
        shift = start
        if retained is not None:
            first = retained.get(pcs[0])
            require(first is not None and all(retained.get(i) == first + i - pcs[0]
                    for i in range(pcs[0], pcs[-1])), "write split during outlining")
            shift += first - pcs[0]
        pcs = [pc + shift for pc in pcs]
        require(previous <= pcs[0] < pcs[-1] <= limit, "site outside handler")
        previous = pcs[-1]
        for dest in range(pcs[0]+1, pcs[-1]):
            require(all(pcs[0] <= origin < pcs[-1] for origin in incoming.get(dest, ())),
                    f"external jump into write at PC {dest}")
        pc = (word_site(code, account, pcs, protected) if kind == "word" else
              clear_site(code, account, pcs, compiler))
        sites.append(dict(kind=kind, account=name, header=account.minimum,
                          ir_line=program.body[index][0], pc=pc))
    return sites


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    parser.add_argument("--no-optimize", action="store_true")
    args = parser.parse_args()
    try:
        report = check_writes(source(args.program.resolve()), not args.no_optimize)
    except (ImportError, ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
