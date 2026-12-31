"""Forward execution of a fixed-account ELF with relocatable ABI pointers."""
import struct
from dataclasses import dataclass
import z3 as z

from rb.branches import _fixed_abi, compare, math, word
from rb.language import check
from rb.sbpf import ALU, JUMPS, LOAD, STORE, LOG64, MEMSET, elf

CLOCK_SYSVAR = 0xd56b5fe9
EVENT_KEY = (0, 0, 0)


READ = {v: k for k, v in LOAD.items()}
WRITE = {v: k for k, v in STORE.items()}
BRANCH = {v: compare[k] for k, v in JUMPS.items()}
ARITH = {v: math[k] for k, v in ALU.items()}


def entry(program, image, *, context=False, metadata_sizes=None, read_views=None, tails=None, word_views=None):
    """Use a valid serialized layout, varying privileges independently of declarations."""
    extended = context or bool(word_views) or bool(tails) or bool(metadata_sizes) or bool(read_views) or any(t == "pubkey" for a in program.accounts.values() for _,t in a.fields.values()) or any(t == "pubkey" for _,t in program.inputs.values()) or len(program.accounts) == 1 and (
        next(iter(program.accounts.values())).flags != {"signer", "mut", "owned"}
        or any(t not in ("u8","u64") for _,t in next(iter(program.accounts.values())).fields.values()))
    if len(program.accounts) > 1 or extended:
        return fixed_multi_entry(program, image, metadata=extended, metadata_sizes=metadata_sizes, read_views=read_views, tails=tails, word_views=word_views)
    check(len(program.accounts) == 1 and next(iter(program.accounts.values())).flags == {"signer", "mut", "owned"},
          "expected one signer mut owned account")
    code, memory, env, _, fields = _fixed_abi(program, image, allow_functions=True)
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



def fixed_multi_entry(program, image, *, metadata=False, metadata_sizes=None, read_views=None, tails=None, word_views=None):
    """Symbolic scalar data on a valid, distinct, fixed-size loader ABI.

    Count, sizes, non-duplicate encoding and input extent are assumptions.
    Every declared permission varies independently. Pubkeys are independent
    symbolic words (conservative even if some keys coincide). Unmodeled
    loads, syscalls and unsupported stores fail closed. Backward branches
    require an explicit proof budget.
    """
    check(1 <= len(program.accounts) <= 4 and not program.remaining and not program.group
          and not program.pdas, "expected one to four fixed accounts")
    check(image == elf(image[120:]) and len(image) % 8 == 0, "unsupported ELF")
    code = list(struct.iter_unpack("<BBhi", image[120:]))
    mem = {(1,0,8):word(len(program.accounts))}
    env, fields, permissions = {}, {}, {}
    pid = [z.FreshConst(z.BitVecSort(64)) for _ in range(4)]
    cursor = 8
    read_views=frozenset(read_views or ())
    matched_views=set()
    word_views=dict(word_views or {})
    matched_words=set()
    check(not set(word_views)&read_views,"overlapping region/key views")
    metadata_sizes = dict(metadata_sizes or {})
    tails=dict(tails or {})
    check(set(tails)<=set(program.accounts) and not set(tails)&set(metadata_sizes),"unknown prefix extent")
    check(set(metadata_sizes) <= set(program.accounts), "unknown metadata-only account")
    def put(offset, width, value):
        loc = (1,offset,width)
        check(loc not in mem, "duplicate ABI field")
        mem[loc] = value
        return loc
    def scalar_field(key, at, kind):
        check(kind in ("u8","u16","u32","u64"), "unsupported scalar field")
        width = int(kind[1:]) // 8
        v = z.FreshConst(z.BitVecSort(width*8))
        value = z.ZeroExt(64-width*8,v) if width < 8 else v
        env[key] = value
        return put(at,width,value)
    def key_field(key, at):
        values = [z.FreshConst(z.BitVecSort(64)) for _ in range(4)]
        env[key] = z.Concat(*reversed(values))
        return [put(at+8*i,8,value) for i,value in enumerate(values)]
    for name, a in program.accounts.items():
        size = a.minimum+tails[name] if name in tails else metadata_sizes.get(name,a.size)
        check(type(size) is int and 0 <= size <= 10*1024*1024
              and (name in tails and "prefix" in a.flags and a.size is None and a.minimum>0 and a.minimum%8==0
                   and type(tails[name]) is int and 8<=tails[name]<=4096 and tails[name]%8==0 or
                   a.size == size and a.size > 0 and name not in metadata_sizes or
                   a.size is None and not a.fields and name in metadata_sizes and "mut" not in a.flags)
              and a.flags <= ({"signer","mut","owned","prefix"} if name in tails else {"signer","mut","owned"})
              and not a.alias and not a.target and not a.pinned and not a.interface
              and ("mut" not in a.flags or "owned" in a.flags), "unsupported fixed account")
        put(cursor,1,word(255))
        for offset, flag, label in ((1,"signer","signer"),(2,"mut","writable")):
            bit = z.FreshConst(z.BitVecSort(1))
            put(cursor+offset,1,z.ZeroExt(63,bit))
            if flag in a.flags:
                permissions[name+"."+label] = bit == 1
        own = []
        if metadata:
            key_field(name+".key",cursor+8)
        for j in range(4):
            if not metadata:
                put(cursor+8+8*j,8,z.FreshConst(z.BitVecSort(64)))
            value = z.FreshConst(z.BitVecSort(64))
            put(cursor+40+8*j,8,value)
            own.append(value == pid[j])
        if "owned" in a.flags:
            permissions[name+".owned"] = z.And(*own)
        if metadata:
            scalar_field(name+".lamports",cursor+72,"u64")
        put(cursor+80,8,word(size))
        for field,(offset,kind) in a.fields.items():
            key = name+"."+field
            if key in word_views:
                extent=word_views[key]
                check(type(extent) is int and 8<=extent<=4096 and extent%8==0 and offset%8==0
                      and kind=="opaque"+str(extent),"invalid fixed word view")
                matched_words.add(key)
                for i in range(extent//8):
                    lane=key+".__word"+str(i)
                    loc=scalar_field(lane,cursor+offset+8*i,"u64")
                    fields[loc]=lane
                continue
            if key in read_views:
                check(kind=="opaque32","expected exact read-only key view")
                matched_views.add(key)
                kind="pubkey"
            elif kind.startswith("opaque"):
                check(metadata, "opaque fields require extended fixed ABI")
                continue  # no memory operations into other opaque regions are admitted
            cells = key_field(key,cursor+offset) if kind == "pubkey" else [scalar_field(key,cursor+offset,kind)]
            for loc in cells:
                fields[loc] = key
        if name in tails:
            for i in range(tails[name]//8):
                key=name+".__tail"+str(i)
                check(key not in env,"tail field name collision")
                loc=scalar_field(key,cursor+88+a.minimum+8*i,"u64")
                fields[loc]=key
        cursor += 10336 + ((size + 7) & ~7)
    check(matched_views==read_views,"unknown read-only key view")
    check(matched_words==set(word_views),"unknown fixed word view")
    put(cursor,8,word(program.input_size))
    cursor += 8
    for name,(offset,kind) in program.inputs.items():
        if kind == "pubkey":
            key_field(name,cursor+offset)
        else:
            scalar_field(name,cursor+offset,kind)
    for j,value in enumerate(pid):
        put(cursor+program.input_size+8*j,8,value)
    return code,mem,env,fields,permissions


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


@dataclass
class CallBoundary:
    """An actual reached call entry, with the complete symbolic VM state."""
    call_pc: int
    state: tuple


def guarded_goal(guard, violation):
    """Specialize a violation using facts from its own path, never globally.

    Keep the original guard in the solver formula, so every SAT witness
    remains a witness of the original obligation. Concat equalities are
    split into their component lanes (for any bit-vector aggregate).
    """
    guard = z.simplify(guard, split_concat_eq=True)
    violation = z.simplify(violation, split_concat_eq=True)
    facts = []
    def flatten(term):
        if z.is_and(term):
            for child in term.children():
                flatten(child)
        else:
            facts.append(term)
    flatten(guard)
    substitutions = {}
    for fact in facts:
        if z.is_not(fact):
            atom = fact.arg(0)
            substitutions[atom.get_id()] = (atom, z.BoolVal(False))
        elif not z.is_true(fact) and not z.is_false(fact):
            substitutions[fact.get_id()] = (fact, z.BoolVal(True))
            if z.is_eq(fact):
                left, right = fact.children()
                if z.is_bv_value(left):
                    left, right = right, left
                if z.is_bv(left) and not z.is_bv_value(left) and z.is_bv_value(right):
                    substitutions[left.get_id()] = (left, right)
    if substitutions:
        violation = z.substitute(violation, *substitutions.values())
    return z.simplify(z.And(guard, violation), local_ctx=True, split_concat_eq=True)


def execute_composed(code, memory, fields, **options):
    """Split at reached first local calls, without recompiling or slicing ELF.

    Returns direct prefix exits and (boundary, suffix exits) groups. The
    caller must prove prefix coverage and coverage conditional on every
    boundary guard. All state, including frame and return PC, is transferred.
    A prefix may reject directly; no presumed route is introduced.
    """
    visits = [0]
    direct, groups = [], []
    for row in execute(code, memory, fields, _cut=True, _visits=visits, **options):
        if isinstance(row, CallBoundary):
            # The dispatcher/call prefix must not modify user-visible fields
            # or emit events. All actual machine state still flows onward.
            _, _, state, _, _, _ = row.state
            check(all(z.eq(state[loc], memory[loc]) for loc in fields)
                  and state.get(EVENT_KEY, ()) == memory.get(EVENT_KEY, ()),
                  "call prefix modified observable state")
            groups.append((row, list(execute(code, memory, fields, _initial=row.state,
                                             _visits=visits, **options))))
        else:
            direct.append(row)
    return direct, groups


def execute(code, memory, fields, *, writable_fields=None, back_edge_limit=None, local_calls=False, clock=None, observe_event=False, clear_regions=False,
            _cut=False, _initial=None, _visits=None, initial_guard=None):
    """Paths are disjoint. Return the actual exit word and full state on each one."""
    check(type(clear_regions) is bool and type(observe_event) is bool and (clock is None or z.is_bv(clock) and clock.size() == 64),
          "invalid syscall observation context")
    check(type(local_calls) is bool, "expected explicit local-call policy")
    check(back_edge_limit is None or type(back_edge_limit) is int and 0 <= back_edge_limit <= 64,
          "expected bounded proof budget from 0 to 64")
    def dead_path(guard):
        guard = z.simplify(guard)
        if z.is_false(guard):
            return
        solver = z.SolverFor("QF_BV")
        solver.set(timeout=12000)
        solver.add(guard)
        check(solver.check() == z.unsat, "inconclusive: feasible or unknown path exceeds backward-edge budget")

    check(initial_guard is None or z.is_bool(initial_guard), "expected Boolean input partition")
    regs = {i: z.FreshConst(z.BitVecSort(64)) for i in range(10)}
    regs.update({1: (1, 0), 10: (10, 0)})
    if _initial is not None:
        pc, r, m, guard, budget, frames = _initial
        pending = [(pc, r.copy(), m.copy(), guard, budget, frames)]
    else:
        pending = [(0, regs, memory.copy(), z.BoolVal(True) if initial_guard is None else initial_guard, 0, ())]
    visits = _visits if _visits is not None else [0]
    while pending:
        pc, regs, mem, guard, back_edges, frames = pending.pop()
        while True:
            visits[0] += 1
            check(0 <= pc < len(code), "program counter outside image")
            check(visits[0] <= 20000, f"unsupported or excessive paths: symbolic path budget exhausted at pc {pc} with {len(pending)} pending states")
            op, pair, off, imm = code[pc]
            pc += 1
            dst, src = pair & 15, pair >> 4
            base = op & ~8
            check(dst <= 10 and src <= 10, "invalid register")
            if op == 0x95:
                check(pair == off == imm == 0, "invalid exit")
                scalar(regs[0])
                if not frames:
                    yield guard, regs[0], mem
                    break
                # sBPFv3 uses fixed frames and restores r6-r9, r10 and the
                # return PC. r0-r5 retain the actual callee result/registers.
                active_frame = 10 + len(frames)
                pc, saved = frames[-1]
                frames = frames[:-1]
                for loc in list(mem):
                    if loc[0] == active_frame:
                        del mem[loc]
                for reg in range(6):
                    if isinstance(regs[reg], tuple) and regs[reg][0] == active_frame:
                        regs[reg] = None  # no escaped pointers to a retired frame
                for reg, value in enumerate(saved, 6):
                    regs[reg] = value
                continue
            if op == 0x85 and src == 0:
                check(dst == off == 0, "invalid syscall")
                syscall = imm & 0xffffffff
                if syscall == CLOCK_SYSVAR and clock is not None:
                    # Clock is a single immutable transaction context; assume
                    # a successful sysvar read. Represent all five ABI words.
                    loc = address(regs[1],0,8)
                    check(loc[0] == 10 + len(frames) and -4096 <= loc[1] <= -40
                          and loc[1] % 8 == 0, "clock buffer outside private frame")
                    for i in range(5):
                        mem[loc[0],loc[1]+8*i,8] = clock if i == 0 else z.FreshConst(z.BitVecSort(64))
                elif syscall == MEMSET and clear_regions:
                    # A successful fixed-length zero fill of modeled writable
                    # account cells only. No opaque bytes, stack, metadata,
                    # partial cells or pointer escapes are admitted.
                    dest=address(regs[1],0,8)
                    value=z.simplify(scalar(regs[2]))
                    count=z.simplify(scalar(regs[3]))
                    check(dest[0]==1 and z.is_bv_value(value) and value.as_long()==0
                          and z.is_bv_value(count) and 0<count.as_long()<=4096 and count.as_long()%8==0,
                          "unsupported clear extent")
                    for offset in range(0,count.as_long(),8):
                        loc=(1,dest[1]+offset,8)
                        check(loc in fields and writable_fields is not None and loc in writable_fields,
                              "clear outside modeled writable cells")
                        mem[loc]=word(0)
                elif syscall == LOG64 and observe_event:
                    event = tuple(scalar(regs[i]) for i in range(1,6))
                    mem[EVENT_KEY] = (*mem.get(EVENT_KEY,()),event)
                else:
                    raise ValueError("unsupported external or local call")
                regs[0] = word(0)
                # Caller-saved r1-r5 are deliberately unconstrained afterward.
                for reg in range(1,6):
                    regs[reg] = z.FreshConst(z.BitVecSort(64))
                continue
            if op == 0x85:
                # Only direct relative local calls. An external syscall
                # (src=0), indirect call or recursive/backward call is not
                # covered by this model.
                check(local_calls and src == 1 and dst == off == 0
                      and 0 <= imm and pc + imm < len(code) and len(frames) < 8,
                      "unsupported external or local call")
                frames += ((pc, tuple(regs[r] for r in range(6, 11))),)
                regs[10] = (10 + len(frames), 0)
                call_pc = pc - 1
                pc += imm
                if _cut and len(frames) == 1:
                    yield CallBoundary(call_pc, (pc, regs, mem, guard, back_edges, frames))
                    break
                continue
            if op == 5 or base in BRANCH:
                check((back_edge_limit is not None or off >= 0) and 0 <= pc + off < len(code),
                      "expected a forward jump or explicit bounded proof")
                cost = int(off < 0)
                exhausted = cost and back_edges >= back_edge_limit
                if op == 5:
                    if exhausted:
                        dead_path(guard)
                        break
                    pc += off
                    back_edges += cost
                    continue
                right = scalar(regs[src]) if op & 8 else word(imm)
                take = z.simplify(branch_condition(base, scalar(regs[dst]), right))
                if z.is_true(take):
                    if exhausted:
                        dead_path(guard)
                        break
                    pc += off
                    back_edges += cost
                elif not z.is_false(take):
                    # A repeated or implied test may be constant under this
                    # path. Keep the entire specialized guard; discard only
                    # syntactic false, never SAT/UNKNOWN or a heuristic guess.
                    taken = guarded_goal(guard, take)
                    remaining = guarded_goal(guard, z.Not(take))
                    if not z.is_false(taken):
                        if exhausted:
                            dead_path(taken)
                        else:
                            pending.append((pc + off, regs.copy(), mem.copy(), taken, back_edges + cost, frames))
                    if z.is_false(remaining):
                        break
                    guard = remaining
                continue
            if op in WRITE or op == 0x7a:
                size = 8 if op == 0x7a else WRITE[op]
                loc = address(regs[dst], off, size)
                value = word(imm) if op == 0x7a else regs[src]
                if loc in fields:
                    check(writable_fields is None or loc in writable_fields, "write to read-only field")
                    mem[loc] = scalar(value) & word((1 << (size * 8)) - 1)
                else:
                    check(loc[0] == 10 + len(frames) and loc[1] in range(-4096, 0, 8) and size == 8,
                          "write outside fields or private stack")
                    mem[loc] = value
                continue
            check(dst != 10, "modified stack base")
            if op in READ:
                loc = address(regs[src], off, READ[op])
                check(loc[0] in (1, 10 + len(frames)), "unsupported memory frame")
                if loc in mem:
                    regs[dst] = mem[loc]
                elif loc[0] == 1 and loc[2] in (2,4,8):
                    # A packed read can span consecutive declared bytes.
                    keys = [(1,loc[1]+i,1) for i in range(loc[2])]
                    check(all(k in mem for k in keys), "unsupported or uninitialized load")
                    v = z.Concat(*(z.Extract(7,0,scalar(mem[k])) for k in reversed(keys)))
                    regs[dst] = z.ZeroExt(64-v.size(),v)
                else:
                    raise ValueError("unsupported or uninitialized load")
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
            elif (op in (0x07, 0x17, 0x0f, 0x1f) and isinstance(regs[dst], tuple)
                  or op == 0x0f and isinstance(regs[src], tuple)):
                # ADD64 accepts either order for a single base and a
                # concrete displacement. SUB64 requires the base on the left.
                left = isinstance(regs[dst], tuple)
                kind, start = regs[dst if left else src]
                delta = word(imm) if not op & 8 else z.simplify(scalar(regs[src if left else dst]))
                check(z.is_bv_value(delta), "symbolic pointer offset is outside fixed ABI proof")
                n = delta.as_signed_long()
                check(-(1 << 31) <= n < (1 << 31), "pointer offset outside fixed ABI proof")
                regs[dst] = kind, start + (n if base == 0x07 else -n)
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
