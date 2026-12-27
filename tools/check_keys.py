"""Check local memory bounds and termination of standalone and linked key operations."""

import argparse
import ast
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rb import ir
from rb.collections import KEY_AT
from rb.compiler import Compiler
from rb.language import Program, expression
from rb.project import source
from tools.check_writes import decode, entrances, instruction, relocate_site, require


@lru_cache(maxsize=256)
def prove(offset, capacity, limit, write):
    """Lift the exact decoded templates below to nonwrapping unsigned coordinates."""
    import z3 as z

    base, k, n, witness = z.Ints("account index count witness")
    top = 1 << 64
    end = base + offset + 32 * capacity
    domain = z.And(base >= 0, end < top, 0 <= k, k < top, 0 <= n, n < top)
    ptr = base + k * 32
    at = ptr + offset
    fits = z.And(k * 32 < top, base <= ptr, ptr < top,
                 base + offset <= at, at + 32 <= end)
    valid = k < capacity
    claims = [z.Implies(valid, fits)]
    if write:
        # Each statement holds for an arbitrary pre-word memory. This also
        # applies after any earlier store, even on a later failing path.
        before = z.Array("before", z.IntSort(), z.BitVecSort(8))
        word = z.BitVec("word", 64)
        for i in range(0, 32, 8):
            addr = at + i
            after = before
            for j in range(8):
                after = z.Store(after, addr+j, z.Extract(8*j+7, 8*j, word))
            outside = z.Or(witness < addr, witness >= addr + 8)
            read = z.Concat(*(after[addr+j] for j in reversed(range(8))))
            claims.append(z.Implies(valid, z.And(
                read == word, z.Implies(outside, after[witness] == before[witness]))))

    witnesses = [valid, z.Not(valid)]
    if limit:
        # Entry is k=0. At a live iteration k<n, both loop versions
        # advance by one key or exit. The zero and rejection edges precede
        # any load. The duplicate edge goes directly to a failure return.
        entered = z.And(0 < n, n <= limit)
        stop = base + 32 * n
        step = ptr + 32
        live = z.And(entered, k < n)
        claims.extend([
            z.Implies(entered, z.And(base < stop, 32 * n < top, stop < top, n <= capacity)),
            z.Implies(live, z.And(valid, fits, at + 32 <= stop + offset,
                                  step == base + 32 * (k + 1), step <= stop,
                                  k + 1 < top, (step < stop) == (k + 1 < n),
                                  0 <= n - (k + 1), n - (k + 1) < n - k)),
        ])
        witnesses.extend([n == 0, n > limit, z.And(live, k + 1 == n)])
        if limit > 1:
            witnesses.append(z.And(live, k + 1 < n))
    solver = z.Solver()
    solver.set(timeout=5000)
    solver.add(domain)
    for case in witnesses:
        require(solver.check(case) == z.sat, "missing bounds witness")
    # Separate counterexample queries keep the four independent array
    # updates out of each other's search. Unknown still fails closed.
    for i, claim in enumerate(claims):
        require(solver.check(z.Not(claim)) == z.unsat, f"unproved key bounds claim {i}")


def uses_key(row):
    return KEY_AT in row or any(
        isinstance(n, ast.Name) and n.id == KEY_AT
        for word in row if isinstance(word, ast.AST) for n in ast.walk(word))


def operands(row, program):
    """Recover the declared span and static operand independently of address emission."""
    write = row[0] == KEY_AT
    error = 13
    if write:
        require("=" in row and row[-2] == "=", "unexpected key copy")
        indexed, peer = expression(row[:-2]), row[-1]
        left, equal = True, False
    else:
        require(row[0] == "require" and len(row) in (2, 4), "unsupported indexed key statement")
        cond = row[1]
        require(isinstance(cond, ast.Compare) and len(cond.ops) == 1
                and isinstance(cond.ops[0], (ast.Eq, ast.NotEq)), "unsupported key comparison")
        if len(row) == 4:
            require(row[2] == "else" and row[3].isdigit(), "unsupported key error")
            error = int(row[3])
        equal = isinstance(cond.ops[0], ast.Eq)
        indexed, peer = cond.left, cond.comparators[0]
        left = isinstance(indexed, ast.Call)
        if not left:
            indexed, peer = peer, indexed
    require(isinstance(indexed, ast.Call) and isinstance(indexed.func, ast.Name)
            and indexed.func.id == KEY_AT and len(indexed.args) == 3 and not indexed.keywords,
            "unexpected key expression")
    field, length, index = indexed.args
    require(all(isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name)
                and x.value.id in program.accounts for x in (field, peer))
            and isinstance(index, ast.Name) and field.attr.endswith("__0")
            and isinstance(length, ast.Constant) and type(length.value) is int
            and 1 <= length.value <= 1024, "expected one fixed account key span")
    table, other = (program.accounts[x.value.id] for x in (field, peer))
    require(all(not a.alias and a.reg in range(6, 10) for a in (table, other))
            and (table is other or table.reg != other.reg), "unsupported key bases")
    require(not write or {"owned", "mut"} <= table.flags, "invalid key destination")
    capacity = length.value
    offset, kind = table.lookup(field.attr)
    prefix = field.attr[:-1]
    size = table.size if table.size is not None else table.minimum
    require(kind == "pubkey" and 88 <= offset and offset + 32*capacity <= 88 + size
            and all(table.fields.get(prefix + str(i)) == (offset + 32*i, "pubkey")
                    for i in range(capacity))
            and prefix + str(capacity) not in table.fields, "noncontiguous key array")
    off, typ = other.lookup(peer.attr)
    size = other.size if other.size is not None else other.minimum
    require(typ == "pubkey" and (off == 8 or 88 <= off <= 88 + size - 32),
            "unsupported comparison key")
    return table, offset, capacity, index.id, other.reg, off, left, write, equal, error


class Window:
    """Consume one contiguous range of actual machine words, with explicit exits."""

    def __init__(self, code, start, stop, compact, handler_end):
        self.code = code
        self.start = self.pc = start
        self.stop = stop
        self.compact = compact
        self.handler_end = handler_end
        self.loads = []
        self.stores = []

    def take(self, *args, **kwargs):
        require(self.pc < self.stop, "truncated guarded site")
        self.pc += 1
        return instruction(self.code, self.pc-1, *args, **kwargs)

    def branch(self, op, dst, src, target, imm=0):
        self.take(op, dst, src, target - self.pc - 1, imm)

    def reject(self, op, dst, src, status, imm=0):
        delta = self.take(op, dst, src, None, imm)[3]
        target = self.pc + delta
        wide = status >= 1 << 31
        require(self.stop <= target and target + 1 + wide < self.handler_end,
                "unexpected failure edge")
        if wide:
            require(status % (1 << 32) == 0, "unsupported mapped status")
            instruction(self.code, target, 0x18)
            target += 1
            instruction(self.code, target, 0, imm=status >> 32)
        else:
            instruction(self.code, target, 0xb7, imm=1 if self.compact and status == 13 else status)
        instruction(self.code, target+1, 0x95)

    def direct(self, reg, offset, capacity, peer, off, left, write, equal, error, end):
        scratch = 4 if left else 5
        self.reject(0x35, 2, 0, 13, capacity)
        self.take(0x27, 2, imm=32)
        self.take(0xbf, scratch, reg)
        self.take(0x0f, scratch, 2)
        for i in range(0, 32, 8):
            if write:
                self.take(0x79, 2, peer, off+i)
                self.stores.append(self.pc)
                self.take(0x7b, scratch, 2, offset+i)
            else:
                self.loads.append(self.pc if left else self.pc+1)
                self.take(0x79, 2, scratch if left else peer, (offset if left else off)+i)
                self.take(0x79, 3, peer if left else scratch, (off if left else offset)+i)
                if equal:
                    self.reject(0x5d, 2, 3, error)
                else:
                    self.branch(0x5d, 2, 3, end)
        if not write and not equal:
            self.reject(0x05, 0, 0, error)

    def scan(self, limit, reg, offset, capacity, peer, off, left, error, protected, optimize,
             *, require_snapshot):
        bound = None
        if self.code[self.pc][0] == 0x79:
            bound = self.take(0x79, 2, 10, None)[3]
            require(-4096 <= bound <= -8 and bound % 8 == 0 and bound not in protected,
                    "invalid length slot")
        require(bound is not None or not require_snapshot, "missing linked count snapshot")
        self.reject(0x25, 2, 0, 13, limit)
        self.branch(0x15, 2, 0, self.stop)
        if self.code[self.pc][0] == 0xbf:
            self.take(0xbf, 5, reg)
            self.take(0x27, 2, imm=32)
            self.take(0x0f, 2, 5)
            self.take(0x79, 4, peer, off)
            loop = self.pc
            for i in range(0, 32, 8):
                self.loads.append(self.pc)
                self.take(0x79, 3, 5, offset+i)
                if i:
                    self.take(0x79, 1, peer, off+i)
                self.branch(0x5d, 3, 1 if i else 4, self.stop-2)
            self.reject(0x05, 0, 0, error)
            self.take(0x07, 5, imm=32)
            self.branch(0xad, 5, 2, loop)
            return "pointer"
        require(bound is not None, "missing count snapshot")
        self.take(0xb7, 2)
        slot = self.take(0x7b, 10, 2, None)[3]
        require(-4096 <= slot <= -8 and slot % 8 == 0 and slot != bound
                and slot not in protected, "overlapping loop slot")
        loop = self.pc
        self.take(0x79, 2, 10, slot)
        if limit == 1 and optimize:
            self.direct(reg, offset, capacity, peer, off, left, False, False, error, self.stop)
            return "single"
        self.direct(reg, offset, capacity, peer, off, left, False, False, error, self.stop-5)
        self.take(0x79, 2, 10, slot)
        self.take(0x07, 2, imm=1)
        self.take(0x7b, 10, 2, slot)
        self.take(0x79, 3, 10, bound)
        self.branch(0xad, 2, 3, loop)
        return "counter"


def inspect_keys(compiler, code, incoming, *, start=0, size=None, retained=None):
    """Use original sections for loop budgets and final ELF PCs for all machine checks."""
    program = compiler.p
    rows = list(program.body)
    require(not any(uses_key(seeds) for _, _, seeds in program.pdas),
            "unsupported key selection in PDA")
    if not any(uses_key(row) for _, row in rows):
        return []
    optimize = compiler.optimize
    end = len(code) if size is None else start + size
    require(0 <= start < end <= len(code), "invalid key handler")
    bounds = {}
    for (name, pc), (_, following) in zip(compiler.sections, compiler.sections[1:]):
        if name.startswith("line "):
            line = int(name.split()[1])
            require(line not in bounds, "ambiguous IR section")
            bounds[line] = pc, following
    protected = {a.slot for a in program.accounts.values()} | {compiler.in_data, compiler.pid}
    sites = []
    previous = start
    for j, (line, row) in enumerate(rows):
        if not uses_key(row):
            continue
        table, offset, cap, index, peer, off, left, write, equal, error = operands(row, program)
        error = compiler.abi_errors.get(f"custom.{error}", error)
        loop_row = rows[j-1][1] if j else []
        loop = loop_row[:1] == ["for"]
        limit = 0
        if loop:
            require(not write and not equal and len(loop_row) == 9
                    and loop_row[1:6] == [index, "in", "0", ".", "."]
                    and loop_row[7] == "limit" and j+1 < len(rows) and rows[j+1][1] == ["done"],
                    "expected a single prefix exclusion")
            limit = int(loop_row[8])
            require(0 < limit <= cap, "scan exceeds key array")
            first, last = rows[j-1][0], rows[j+1][0]
            if line not in bounds and last not in bounds:
                last = first
            else:
                require(line in bounds and last in bounds, "incomplete loop")
        else:
            first = last = line
        require(first in bounds and last in bounds, "unmapped key site")
        local_stop = bounds[last][1]
        pc, stop = relocate_site([bounds[first][0], local_stop], start, retained,
                                 previous, end, incoming, "key operation")
        window = Window(code, pc, stop, compiler.compact_errors, end)
        if loop:
            kind = window.scan(limit, table.reg, offset, cap, peer, off, left, error, protected,
                               optimize, require_snapshot=size is not None)
            expected = None if kind == "single" else limit - 1
            require(compiler.repeat_bounds.get(local_stop-1) == expected, "incorrect back edge budget")
        else:
            require(index in program.inputs, "expected direct input index")
            pos, typ = program.inputs[index]
            require(typ in ("u8", "u64"), "unsupported input index")
            base = 0
            if not optimize:
                window.take(0x79, 5, 10, compiler.in_data)
                base = 5
            window.take(0x71 if typ == "u8" else 0x79, 2, base, pos)
            window.direct(table.reg, offset, cap, peer, off, left, write, equal, error, stop)
            kind = "write" if write else "compare"
        require(window.pc == stop, "unexpected trailing instructions")
        prove(offset, cap, limit, write)
        sites.append(dict(kind=kind, account=table.name, offset=offset-88,
                          capacity=cap, limit=limit, ir_line=line, pc=pc, end=stop,
                          loads=window.loads, stores=window.stores))
        previous = stop
    return sites


def check_keys(text, optimize=True, *, compact_errors=False):
    blob = ir.encode(text, native_loops=True)
    compiler = Compiler(Program(blob), optimize)
    compiler.compact_errors = compact_errors
    image, _ = compiler.build()
    code = decode(image)
    sites = inspect_keys(compiler, code, entrances(code))
    require(sites, "no runtime key selections")
    return dict(scope="standalone local fixed key bounds", optimized=optimize,
                compact_errors=compact_errors, ir_sha256=sha256(blob).hexdigest(),
                elf_sha256=sha256(image).hexdigest(), sites=sites)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("program", type=Path)
    parser.add_argument("--no-optimize", action="store_true")
    parser.add_argument("--compact-errors", action="store_true")
    args = parser.parse_args()
    try:
        report = check_keys(source(args.program.resolve()), not args.no_optimize,
                            compact_errors=args.compact_errors)
    except (ImportError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))
