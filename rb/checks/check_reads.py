"""Optional linked verification of checked load8/16/32/64 in the entry body."""
import ast
from functools import lru_cache

from .check_writes import (TracedCompiler, account_base, instruction,
                                relocate_site, require)


WIDTHS = {"load8": 1, "load16": 2, "load32": 4, "load64": 8}
LOAD = {1: 0x71, 2: 0x69, 4: 0x61, 8: 0x79}


def scalar(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in WIDTHS)


class ReadCompiler(TracedCompiler):
    """Markers move with register allocation and do not change emitted code."""

    def __init__(self, program, optimize=True):
        super().__init__(program, optimize)
        self.reads = []

    def value(self, node, *args, **kwargs):
        result = super().value(node, *args, **kwargs)
        if scalar(node):
            self.reads.append((self.body_index, ast.dump(node), len(self.sections)))
            self.sections.append(("scalar read end", len(self.insns)))
        return result


@lru_cache(maxsize=4)
def prove_read(width):
    import z3 as z

    base, length, offset = z.Ints("read_base read_length read_offset")
    top = 1 << 64
    end = base + 88 + length
    domain = z.And(base >= 0, length >= 0, end < top, offset >= 0, offset < top)
    enough = length >= width
    valid = z.And(enough, offset <= length - width)
    ptr = base + offset
    claims = z.And(
        z.Implies(enough, z.And(0 <= length-width, length-width < top)),
        valid == (offset + width <= length),
        z.Implies(valid, z.And(base <= ptr, ptr < top, base+88 <= ptr+88,
                                ptr+88+width <= end)))
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(domain)
    for witness in (z.Not(enough), z.And(valid, offset+width == length),
                    z.And(enough, offset+width == length+1)):
        require(solver.check(witness) == z.sat, "missing scalar boundary")
    require(solver.check(z.Not(claims)) == z.unsat, "unproved scalar bounds")


def declared(program):
    for i, (_, row) in enumerate(program.body):
        calls = [n for word in row if isinstance(word, ast.AST)
                 for n in ast.walk(word) if scalar(n)]
        require(not any(isinstance(w, str) and w in WIDTHS for w in row),
                "unsupported raw load")
        if not calls:
            continue
        require(len(calls) == 1 and row[0] == "let" and row[-1] is calls[0],
                "expected a single checked scalar read")
        yield i, calls[0]


def retained_base(code, incoming, start, use, slot, *, reg=5):
    """Find a dominating reload of the same frame word on a single entry path."""
    from .check_writes import BRANCHES

    for pc in range(use-1, max(start-1, use-129), -1):
        require(not incoming.get(pc+1), "alternate entry after pointer reload")
        op, dst, src, off, imm = code[pc]
        if (op, dst, src, off, imm) == (0x79, reg, 10, slot, 0):
            return pc
        if op in BRANCHES and op != 0x05:
            continue
        if op in (0x7b, 0x73, 0x6b, 0x63) and dst == 10:
            width = {0x7b: 8, 0x73: 1, 0x6b: 2, 0x63: 4}[op]
            require(off+width <= slot or off >= slot+8, "overwritten pointer slot")
            continue
        require(dst != reg and (op in LOAD.values() or op & 7 in (4, 7)),
                "unproved scalar account base")
    raise ValueError("missing pointer reload")


def inspect_reads(compiler, code, incoming, *, start, size, retained, passes=()):
    program = compiler.p
    reads = list(declared(program))
    require([(idx, ast.dump(node)) for idx, node in reads]
            == [(idx, node) for idx, node, _ in compiler.reads], "missing or reordered read")
    result = []
    previous, limit = start, start + size
    for (idx, node), (_, _, section) in zip(reads, compiler.reads):
        base, offset = node.args
        member = bool(passes and base.id in program.group)
        account = (program.group[base.id] if member else
                   program.accounts.get(base.id) or compiler.lookup_accounts.get(base.id))
        require(account is not None, "unresolved scalar load account")
        require(not account.alias, "unsupported scalar alias")
        width = WIDTHS[node.func.id]
        direct = (account.minimum and isinstance(offset, ast.Constant)
                  and type(offset.value) is int and 0 <= offset.value <= account.minimum - width
                  and offset.value + 88 <= 32767)
        # A second guarded read of the same prefix can retain r5 even for
        # fixed roles beyond r6-r9. Require the same dominating reload and
        # single-entry path as for group members. No syscall may intervene.
        repeat = (account.reg is None and account.slot is not None and account.minimum
                  and not direct and bool(result) and result[-1]["account"] == base.id
                  and result[-1]["kind"] == "guarded" and idx not in compiler.record_accesses)
        scoped = member or base.id in compiler.lookup_accounts or repeat
        span = (1 if direct else 7) + int(account.reg is None and not scoped)
        record = compiler.record_accesses.get(idx)
        reuse = compiler.record_reuse.get(idx)
        if record:
            span = 1 if reuse is not None else 3 + int(record.stride != 1) + int(account.reg is None)
            block, local = divmod(record.offset, 32680)
            shift = block*32680
            if reuse is None and shift:
                span += 1
        name, stop = compiler.sections[section]
        require(name == "scalar read end", "missing read boundary")
        lo, end = relocate_site([stop-span, stop], start, retained, previous, limit,
                                incoming, "scalar read")
        if record:
            from .check_induction import check_address
            if reuse is None:
                pc, proof = check_address(compiler, code, incoming, idx, lo, account, offset.id,
                                          width, start, limit, retained)
                if shift:
                    instruction(code, pc, 0x07, 4, imm=shift)
                    pc += 1
            else:
                from .check_induction import prove_record, source_formula
                prev = result[-1]
                prior = compiler.record_accesses[reuse]
                require(reuse == reads[len(result)-1][0] and prev["account"] == base.id
                        and prior.offset // 32680 == block
                        and prior._replace(offset=record.offset) == record, "different record base")
                source_formula(compiler, record, idx, offset.id)
                proof = dict(prev.get("induction") or prev["selection"], offset=record.offset)
                prove_record(record.count, record.stride, record.offset, width, proof["extent"])
                require(not any(incoming.get(j) for j in range(previous, lo+1))
                        and all((op, d, s) in ((0x79, 2, 10), (0x7b, 10, 2))
                                and off != proof["slot"] for op, d, s, off, _ in code[previous:lo]),
                        "invalid retained record base")
                pc = lo
            require(pc == end-1, "invalid record read length")
            instruction(code, pc, LOAD[width], 2, 4, 88+local)
            site = dict(account=base.id, width=width, ir_line=program.body[idx][0], pc=pc, start=lo)
            if reuse is not None:
                site["base_from"] = prev["pc"]
            if record.origin == "loop":
                site.update(kind="record", induction=proof)
            else:
                site.update(kind="selected", selection=proof)
            result.append(site)
            previous = end
            continue
        if scoped:
            reload = retained_base(code, incoming, start, lo, account.slot)
            if member:
                # inspect_passes proves this slot is bound on every iteration
                # and preserved until the latch. Never reuse a previous pass.
                require(any(p["account"] == base.id and p["binding"] < reload
                            and end <= p["latch"] for p in passes),
                        "scalar read outside owned group binding")
            reg, pc = 5, lo
        else:
            reg, pc = account_base(code, lo, account)
        if direct:
            instruction(code, pc, LOAD[width], 2, reg, 88+offset.value)
        else:
            instruction(code, pc, 0xbf, 4, reg)
            instruction(code, pc+1, 0x79, 3, 4, 80)
            instruction(code, pc+2, 0xa5, 3, off=None, imm=width)
            instruction(code, pc+3, 0x17, 3, imm=width)
            # Allocation may rename r2. Prove the bound for any offset at
            # this comparison. The next word must consume that same register
            # without an intervening write or a second entry into the site.
            index = instruction(code, pc+4, 0x2d, None, 3, off=None)[1]
            require(index == 2 or (compiler.register_alloc and 0 <= index < 10
                                   and index not in (3, 4, reg)),
                    f"unexpected instruction at PC {pc+4}, invalid scalar offset register")
            for guard in (pc+2, pc+4):
                fail = guard + 1 + code[guard][3]
                require(end <= fail and fail+1 < limit, "invalid read rejection")
                instruction(code, fail, 0xb7, imm=13)
                instruction(code, fail+1, 0x95)
            instruction(code, pc+5, 0x0f, 4, index)
            instruction(code, pc+6, LOAD[width], 2, 4, 88)
            prove_read(width)
        result.append(dict(account=base.id, width=width, ir_line=program.body[idx][0],
                           pc=end-1, start=lo, kind="prefix" if direct else "guarded"))
        if scoped:
            result[-1]["base_pc"] = reload
        previous = end
    return result
