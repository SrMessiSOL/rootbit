"""Conservative allocation of private scalar spills in checked handlers."""
import re

from .sbpf import ALU, FP, JUMPS, LOAD, STORE
from .schedule import compact

BRANCH = {5} | set(JUMPS.values()) | {x + 8 for x in JUMPS.values()}
ARITH = set(ALU.values()) | {x + 8 for x in ALU.values()}
READ = set(LOAD.values())
WRITE = set(STORE.values())
REGS = (1 << 11) - 1
STACK = ((1 << 512) - 1) << 11
ALL = REGS | STACK


def word(off):
    return 1 << (10 - off // 8) if -4096 <= off <= -8 and off % 8 == 0 else 0


def effects(op, d, s, off):
    """Return masks of possible reads and certain definitions.

    Assume indirect reads may observe the entire frame. Only an aligned
    full-word direct write kills a stack value. A syscall can see every
    register and every byte. Unknown operations have the same barrier.
    """
    dst, src = 1 << d, 1 << s
    if op == 0:
        return 0, 0
    if op in (0xb7, 0x18):
        return 0, dst
    if op == 0xbf:
        return src, dst
    if op in BRANCH:
        return (0 if op == 5 else dst | (src if op & 8 else 0)), 0
    if op in ARITH:
        return dst | (src if op & 8 else 0), dst
    if op in READ:
        slot = word(off) if s == FP and op == LOAD[8] else 0
        return src | (slot or STACK), dst
    if op in WRITE:
        slot = word(off) if d == FP and op == STORE[8] else 0
        return dst | src, slot
    if op == 0x95:
        return 1, 0
    return ALL, 0


def liveness(c, outside_frame=(), private_calls=(), *, effect=effects):
    """Before each instruction, including all branch targets and loop latches."""
    code = c.insns
    n = len(code)
    fail = set(c.failures.values())
    # A folded loop still ends its preceding scratch words' lifetimes.
    # These private slots would be reinitialized by the index and lets.
    # Use remapped sections, since each compaction can move the entry.
    expired = {c.sections[section][1]: sum(word(slot) for slot in slots)
               for section, slots in getattr(c, "expired_loop_slots", {}).items()}
    edges, changes = [], []
    for pc, (op, d, s, off, _, _) in enumerate(code):
        dst = n
        if op in BRANCH:
            if off not in fail:
                if off not in c.labels:
                    return None
                dst = c.labels[off]
        elif op & 7 == 5 and op not in (0x85, 0x95):
            return None
        edges.append(dst)
        uses, defs = effect(op, d, s, off)
        if pc in private_calls:
            # The checked callee is register-only. Conservatively keep every
            # incoming register live; no caller-frame byte can be observed.
            uses, defs = REGS, 0
        defs |= expired.get(pc, 0)
        if pc in outside_frame and op in READ and s != FP:
            uses &= ~STACK
        changes.append((uses, defs))
    # The normal and error epilogues set r0 and then exit. They do
    # not read a caller-local value. Bound compile time on deep loops.
    live = [0] * (n + 1)
    for _ in range(32):
        stable = True
        for i in reversed(range(n)):
            op = code[i][0]
            out = live[edges[i]]
            if op not in (5, 0x95):
                out |= live[i + 1]
            uses, defs = changes[i]
            mask = (out & ~defs) | uses
            if live[i] != mask:
                live[i] = mask
                stable = False
        if stable:
            return live
    return None


def protected(c):
    blocked = set()
    for lo, hi in c.write_sections:
        blocked.update(range(c.sections[lo][1], c.sections[hi][1]))
    return blocked


def input_accesses(c):
    """Prove that a memory access addresses the input region, not the frame.

    Entry r1 points at the start of the serialized transaction in a
    different VM region than r10. Track exact byte offsets from that
    address in registers and aligned frame words. At each join intersect
    facts. Forget every pointer at backedge targets.
    """
    facts = {1: 0}
    incoming, result, writes = {}, set(), set()
    failures = set(c.failures.values())
    loops = {c.labels[off] for pc, (op, _, _, off, _, _) in enumerate(c.insns)
             if op in BRANCH and off in c.labels and c.labels[off] <= pc}
    for pc, (op, d, s, off, imm, _) in enumerate(c.insns):
        if pc in incoming:
            other = incoming.pop(pc)
            if pc and c.insns[pc - 1][0] == 5:
                facts = other
            else:
                facts = {k: v for k, v in facts.items() if other.get(k) == v}
        if pc in loops:
            facts.clear()
        if op in BRANCH:
            if off not in failures:
                target = c.labels.get(off)
                if target is None:
                    return set(), set()
                if target > pc:
                    other = incoming.get(target, facts)
                    incoming[target] = {k: v for k, v in facts.items() if other.get(k) == v}
            if op == 5:
                facts.clear()
        elif op in READ:
            if s in facts and 0 <= facts[s] + off < (1 << 32) - 7:
                result.add(pc)
            if op == LOAD[8] and s == FP and word(off) and off in facts:
                facts[d] = facts[off]
            else:
                facts.pop(d, None)
        elif op in WRITE:
            if d == FP and op == STORE[8] and word(off):
                if s in facts:
                    facts[off] = facts[s]
                else:
                    facts.pop(off, None)
            elif d in facts and 0 <= facts[d] + off < (1 << 32) - 7:
                writes.add(pc)
            else:
                # An indirect or partial write can change a saved pointer.
                facts = {k: v for k, v in facts.items() if k >= 0}
        elif op == 0xbf and s in facts:
            facts[d] = facts[s]
        elif op == ALU["+"] and d in facts and 0 <= imm < 1 << 31:
            facts[d] += imm
        elif op in ARITH or op in (0xb7, 0x18, 0xbf):
            facts.pop(d, None)
        elif op != 0:
            # Calls, exits and unknown instructions end all facts.
            facts.clear()
    return result, writes


def input_reads(c):
    return input_accesses(c)[0]


def short_operand(c, start, live, outside):
    """Keep a left word live while computing a short right operand.

    Match spill L, load a word, apply one immediate, spill R, reload L
    and R into different registers. Both stack words must be dead there.
    The caller disallows alternate entries and protected intervals.
    """
    code = c.insns
    a, load, op, b, left, right = code[start:start + 6]
    if (a[:2] != (STORE[8], FP) or b[:3] != a[:3] or not word(a[3])
            or not word(b[3]) or a[3] == b[3]
            or left[:4] != (LOAD[8], a[2], FP, a[3])
            or right[0] != LOAD[8] or right[2:4] != (FP, b[3])
            or op[0] not in ALU.values() or op[1] != a[2]
            or load[0] not in READ or load[1] != a[2]):
        return False
    dst, src = right[1], a[2]
    if (dst == src or FP in (dst, src)
            or live[start + 6] & (word(a[3]) | word(b[3]))):
        return False
    if start + 1 not in outside and not (
            load[0] == LOAD[8] and load[2] == FP and word(load[3]) and load[3] != a[3]):
        return False
    code[start + 1] = (load[0], dst, *load[2:5], load[5].replace(f" r{src},", f" r{dst},", 1))
    code[start + 2] = (op[0], dst, *op[2:5], op[5].replace(f"r{src} ", f"r{dst} ", 1))
    return True


def external_reads(c):
    """Keep emitter facts only for intact instruction objects."""
    outside = input_reads(c)
    if getattr(c, "private_spills", False):
        outside.update(pc for pc, insn in enumerate(c.insns)
                       if c.input_loads.get(id(insn)) is insn)
    return outside


def retire_private(c):
    """Shorten independent arithmetic and discard unobserved full spills."""
    outside = external_reads(c)
    # The bound and data origin of an affine record load are checked
    # separately. A relocated record read cannot observe a private spill.
    if getattr(c, "record_accesses", None):
        outside.update(pc for name, pc in c.sections if name == "record field")
    if not outside:
        return
    live = liveness(c, outside)
    if live is None:
        return
    barriers = protected(c)
    joins = set(c.labels.values())
    dead = {pc for pc, (op, d, _, off, _, _) in enumerate(c.insns)
            if op == STORE[8] and d == FP and pc not in barriers
            and word(off) and not live[pc + 1] & word(off)}
    limit = 0
    for start in range(len(c.insns) - 5):
        if start < limit or c.insns[start][0] != STORE[8]:
            continue
        if (barriers.isdisjoint(range(start, start + 6))
                and joins.isdisjoint(range(start + 1, start + 6))
                and short_operand(c, start, live, outside)):
            dead.update((start, start + 3, start + 4, start + 5))
            limit = start + 6
    if dead:
        compact(c, dead)


def reuse_words(c):
    """A direct spill or reload makes one register equal to one frame word.

    Keep at most one fact per register. Unlike single-use promotion, a
    redundant reload can disappear even when a later reader needs the spill.
    """
    known, skip = {}, set()
    joins = set(c.labels.values())
    barriers = protected(c)
    failures = set(c.failures.values())
    for pc, (op, d, s, off, _, _) in enumerate(c.insns):
        if pc in joins:
            known.clear()
        if pc in barriers:
            known.clear()
            continue
        if op == LOAD[8] and s == FP and d != FP and word(off):
            if known.get(d) == off:
                skip.add(pc)
            known[d] = off
        elif op == STORE[8] and d == FP and word(off):
            # A different aligned word cannot overlap this store.
            known = {r: slot for r, slot in known.items() if slot != off}
            known[s] = off
        else:
            uses, defs = effects(op, d, s, off)
            if (op in WRITE or uses == ALL or defs & (1 << FP) or op == 0x95
                    or (op in BRANCH and off not in failures)):
                known.clear()
            elif defs & (1 << d):
                known.pop(d, None)
    if not skip:
        return
    compact(c, skip)
    # Only fresh liveness can justify deleting a newly unobserved store.
    live = liveness(c)
    if live is not None:
        barriers = protected(c)
        dead = {pc for pc, (op, d, _, off, _, _) in enumerate(c.insns)
                if op == STORE[8] and d == FP and pc not in barriers
                and word(off) and not live[pc + 1] & word(off)}
        if dead:
            compact(c, dead)


def reuse_predicates(c):
    """Keep a single value through branches with identical incoming facts.

    Loads require the same base, width, offset and destination. Even an
    unrelated store could alias a load. A literal, however, remains in
    its register across stores. Calls and all other operations drop the
    fact. A backedge forces an unknown value on entry to its target.
    """
    joins = set(c.labels.values())
    barriers = protected(c)
    incoming = {}
    for pc, (op, _, _, target, _, _) in enumerate(c.insns):
        if op in BRANCH and target in c.labels and c.labels[target] <= pc:
            incoming[c.labels[target]] = None

    skip = set()
    last = None
    for pc, insn in enumerate(c.insns):
        op, dst, src, off, _, _ = insn
        if pc in joins:
            # At a join after an unconditional jump, no fallthrough edge
            # exists. Otherwise the fallthrough must agree too.
            edge = incoming.get(pc)
            if not pc or (c.insns[pc - 1][0] != 5 and last != edge):
                last = None
            else:
                last = edge
        if pc in barriers:
            last = None
        if op in BRANCH:
            if off in c.labels:
                target = c.labels[off]
                incoming[target] = last if incoming.get(target, last) == last else None
            if op == 5:
                last = None
        elif pc in barriers:
            continue
        elif op == 0xb7 or (op in READ and dst != src and src != FP):
            if last == insn[:5]:
                skip.add(pc)
            last = insn[:5]
        elif not (op in WRITE and last and last[0] == 0xb7):
            last = None
    if skip:
        compact(c, skip)


def reuse_literals(c, *, frozen=()):
    """Track exact immediate encodings along a single fallthrough path.

    A duplicate in the same destination needs no instruction. For a
    two-slot LDDW in another register, one move suffices. Never edit
    either half when the continuation is protected or a possible entry.
    """
    code = c.insns
    entries = set(c.labels.values())
    barriers = protected(c)
    barriers.update(frozen)
    known, skip = {}, set()
    pc = 0
    while pc < len(code):
        at = pc
        op, dst, src, off, imm, _ = code[at]
        pc += 1
        if at in entries:
            known.clear()
        if at in barriers:
            known.clear()
            continue
        if op in (0xb7, 0x18) and dst != FP and not src and not off:
            high = None
            if op == 0x18:
                if (pc >= len(code) or code[pc][:4] != (0, 0, 0, 0)
                        or pc in entries or pc in barriers):
                    known.clear()
                    continue
                high = code[pc][4]
                pc += 1
            literal = op, imm, high
            if known.get(dst) == literal:
                skip.update(range(at, pc))
            elif high is not None:
                source = next((r for r, value in known.items() if value == literal), None)
                if source is not None:
                    code[at] = (0xbf, dst, source, 0, 0, f"mov r{dst}, r{source}")
                    skip.add(at + 1)
            known[dst] = literal
        elif op in READ or op in ARITH or op == 0xbf:
            known.pop(dst, None)
        elif op == 5 or (op not in BRANCH and op not in WRITE):
            known.clear()
    if skip:
        return compact(c, skip)


def scalar_run(c, live, joins, pc, hi):
    """Bound a single-definition lifetime ending before its next entry."""
    mask = 1 << c.insns[pc][1]
    end, updated = pc, False
    while live[end + 1] & mask:
        end += 1
        if end >= hi or end in joins or end - pc > 64:
            return None
        op, d, s, off, _, _ = c.insns[end]
        if op in BRANCH and off in c.labels and live[c.labels[off]] & mask:
            return None
        if effects(op, d, s, off)[1] & mask:
            if op not in ARITH:
                return None
            updated = True
    return end, updated


def rename_run(code, first, last, reg):
    old = code[first][1]
    token = re.compile(rf"\br{old}\b")
    for pc in range(first, last + 1):
        op, d, s, off, imm, text = code[pc]
        if d == old and (op in READ or op in ARITH or op in WRITE or op in BRANCH):
            d = reg
        if s == old and (op in READ or op in WRITE or op == 0xbf
                         or op & 8 and (op in ARITH or op in BRANCH)):
            s = reg
        code[pc] = (op, d, s, off, imm, token.sub(f"r{reg}", text))


def read_groups(c, lo, hi, live, joins, entries, outside):
    """Group equal loads under one dominating read. A later entry must
    retain the first read on every incoming path, including nested skips.
    """
    sources, groups = {}, []
    for pc in range(lo, hi):
        op, d, s, off, _, _ = c.insns[pc]
        if pc in joins:
            sources = {k: g for k, g in sources.items() if g[0][0] < entries.get(pc, -1)}
            if getattr(c, "private_spills", False):
                sources = {k: g for k, g in sources.items() if k[1] != FP}
        if op in WRITE:
            # Two distinct aligned words in this frame are disjoint. An
            # unknown address can still change any previously loaded word.
            aligned = getattr(c, "private_spills", False) and op == STORE[8] and word(off)
            sources = {k: g for k, g in sources.items() if d == FP and
                       (g[0][0] in outside or (aligned and k[:2] == (LOAD[8], FP)
                                                and word(k[2]) and k[2] != off))}
        if effects(op, d, s, off)[1] & (1 << d):
            sources = {k: g for k, g in sources.items() if k[1] != d}
        if op not in READ or d == s:
            continue
        run = scalar_run(c, live, joins, pc, hi)
        if run is None:
            continue
        end, updated = run
        if s == FP and getattr(c, "private_spills", False):
            # Keep address reloads in their original locations. Linked
            # memory proofs consume the base register at the use site.
            if any((k in READ and b == d) or (k in WRITE and a == d) or (k == 0xbf and b == d)
                   for k, a, b, *_ in c.insns[pc + 1:end + 1]):
                continue
        key = (op, s, off)
        if key not in sources:
            sources[key] = []
            groups.append(sources[key])
        group = sources[key]
        if group and group[-1][1] >= pc:
            continue
        group.append((pc, end))
        if updated:
            sources.pop(key)
    return groups


def retain_reads(c):
    """Use a spare register for disjoint runs of a repeated read.

    Every run dies before its next entry. Only the last may update the
    retained value. No additional operation executes on any path.
    """
    live = liveness(c)
    if live is None:
        return
    outside = external_reads(c)
    barriers = protected(c)
    joins = set(c.labels.values())
    code, skip = c.insns, set()
    entries = {}
    for pc, (op, _, _, target, _, _) in enumerate(code):
        if op in BRANCH and target in c.labels:
            dst = c.labels[target]
            entries[dst] = min(entries.get(dst, pc), pc if dst > pc else -1)
    lo = 0
    while lo < len(code):
        hi = lo
        while hi < min(len(code), lo + 128) and hi not in barriers:
            if hi > lo and hi in joins and entries.get(hi, -1) < lo:
                break
            op, d, s, off, _, _ = code[hi]
            uses, defs = effects(op, d, s, off)
            if (uses == ALL or op in (5, 0x95) or defs & (1 << FP)
                    or op in BRANCH and off in c.labels and c.labels[off] <= hi):
                break
            hi += 1
        groups = read_groups(c, lo, hi, live, joins, entries, outside)
        reserved = [0] * (hi - lo)
        for group in sorted(groups, key=len, reverse=True):
            if len(group) < 2:
                break
            start, end = group[0][0], group[-1][1]
            busy = live[start] | (1 << FP)
            for pc in range(start, end + 1):
                uses, defs = effects(*code[pc][:4])
                busy |= uses | defs | reserved[pc - lo]
            free = REGS & ~busy
            if not free:
                continue
            reg = free.bit_length() - 1
            for pc in range(start, end + 1):
                reserved[pc - lo] |= 1 << reg
            for first, last in group:
                if first != start:
                    skip.add(first)
                rename_run(code, first, last, reg)
        lo = max(hi, lo + 1)
    if skip:
        compact(c, skip)




def scalar_consumer_run(c, first, source, live, entries, barriers):
    """Find a read-only scalar lifetime within one proven fallthrough path.

    Never substitute a value used as an address, copied to another register,
    written to the frame, mutated, or carried through a nonterminal branch.
    This also keeps the linked memory proof's address reloads intact.
    """
    dest = c.insns[first][1]
    mask = 1 << dest
    if not live[first + 1] & mask:
        return None
    for pc in range(first + 1, min(len(c.insns), first + 33)):
        if pc in entries or pc in barriers:
            return None
        op, d, s, off, _, _ = c.insns[pc]
        uses, defs = effects(op, d, s, off)
        if (uses == ALL or defs & (mask | (1 << source))
                or op in (5, 0x95)
                or op in BRANCH and off not in c.failures.values()):
            return None
        if uses & mask:
            if not (op in ARITH and op & 8 and s == dest
                    or op in BRANCH and (d == dest or op & 8 and s == dest)):
                return None
        if not live[pc + 1] & mask:
            return pc
    return None


def forward_private_words(c):
    """Keep an initialized frame word in its equal register across input writes.

    A direct full-word spill can be replaced by its live register value only
    if exact input-region provenance excludes aliasing stores. Unknown writes,
    calls, branch entries, backedges and protected proof regions kill facts.
    After rewriting register-only consumers, recompute liveness before dropping
    any now-unobserved frame store. No ABI, account, guard or error is changed.
    """
    if c.verify_all or getattr(c, "leaves", None) or getattr(c, "outlining", False):
        return
    live = liveness(c)
    if live is None:
        return
    _, external_writes = input_accesses(c)
    known, skip, forwarded = {}, set(), set()
    entries, barriers = set(c.labels.values()), protected(c)
    code = c.insns
    pc = 0
    while pc < len(code):
        op, d, s, off, _, _ = code[pc]
        if pc in entries or pc in barriers:
            known.clear()
        if pc in barriers:
            pc += 1
            continue
        if op == LOAD[8] and s == FP and d != FP and word(off):
            if known.get(d) == off:
                if scalar_consumer_run(c, pc, d, live, entries, barriers) is not None:
                    skip.add(pc)
                    forwarded.add(off)
            else:
                source = next((r for r, slot in known.items() if slot == off and r != FP), None)
                end = (scalar_consumer_run(c, pc, source, live, entries, barriers)
                       if source is not None else None)
                if end is not None:
                    # The original destination is dead at the end and the
                    # equal register is never redefined in this interval.
                    token = re.compile(rf"\br{d}\b")
                    for j in range(pc + 1, end + 1):
                        k, a, b, delta, imm, text = code[j]
                        next_a = source if k in BRANCH and a == d else a
                        next_b = source if k in (ARITH | BRANCH) and k & 8 and b == d else b
                        if (next_a, next_b) != (a, b):
                            code[j] = (k, next_a, next_b, delta, imm, token.sub(f"r{source}", text))
                    skip.add(pc)
                    forwarded.add(off)
                    # Other definitions inside the interval may kill facts.
                    known.clear()
                    pc = end + 1
                    continue
            known[d] = off
        elif op == STORE[8] and d == FP and word(off):
            known = {r: slot for r, slot in known.items() if slot != off}
            known[s] = off
        elif op in WRITE and pc in external_writes:
            pass
        else:
            uses, defs = effects(op, d, s, off)
            if (op in WRITE or uses == ALL or defs & (1 << FP) or op == 0x95
                    or op in BRANCH and off not in c.failures.values()):
                known.clear()
            elif defs & (1 << d):
                known.pop(d, None)
        pc += 1
    if not skip:
        return
    compact(c, skip)
    live = liveness(c, external_reads(c))
    if live is not None:
        barriers = protected(c)
        dead = {pc for pc, (op, d, _, off, _, _) in enumerate(c.insns)
                if op == STORE[8] and d == FP and off in forwarded and pc not in barriers
                and word(off) and not live[pc + 1] & word(off)}
        if dead:
            compact(c, dead)


def cleanup_scalar_registers(c):
    """Remove only side-effect-free copies and literals proved dead or equal.

    Work on the final private allocation, after normal register scheduling.
    Keep all loads, stores, checks, calls and their order. A wide literal is
    atomic. Do not rewrite linked-proof intervals or cross a basic-block
    entry; calls and unknown instructions discard all equality facts.
    """
    if c.verify_all or getattr(c, "leaves", None) or getattr(c, "outlining", False):
        return
    # Repeat because deleting a dead copy can make its producer dead.
    for _ in range(4):
        live = liveness(c)
        if live is None:
            return
        code = c.insns
        entries = set(c.labels.values())
        barriers = protected(c)
        known, skip = {}, set()
        pc = 0
        while pc < len(code):
            at = pc
            op, dst, src, off, imm, _ = code[at]
            pc += 1
            if at in entries or at in barriers:
                known.clear()
            if op == 0x18:
                # LDDW occupies two slots and no entry may target its high word.
                if (pc >= len(code) or code[pc][:4] != (0, 0, 0, 0)
                        or pc in entries or pc in barriers):
                    known.clear()
                    continue
                high = code[pc][4]
                pc += 1
                token = ("literal", (imm & 0xffffffff) | ((high & 0xffffffff) << 32))
            elif op == 0xb7:
                low = imm & 0xffffffff
                token = ("literal", low if low < (1 << 31) else low | 0xffffffff00000000)
            elif op == 0xbf:
                token = known.get(src)
                if token is None:
                    token = ("register", src, at)
                    known[src] = token
            else:
                uses, defs = effects(op, dst, src, off)
                if (at in barriers or uses == ALL or defs & (1 << FP)
                        or op in (5, 0x95) or op in BRANCH and off not in c.failures.values()):
                    known.clear()
                else:
                    for reg in range(11):
                        if defs & (1 << reg):
                            known.pop(reg, None)
                continue
            if dst == FP or at in entries or at in barriers:
                known.clear()
                continue
            if (not live[pc] & (1 << dst) or known.get(dst) == token
                    or op == 0xbf and dst == src):
                skip.update(range(at, pc))
                # A dead definition does not establish a new fact.
                if known.get(dst) != token:
                    known.pop(dst, None)
            else:
                known[dst] = token
        if not skip:
            return
        compact(c, skip)



def reaching_words(c):
    """Remove repeated loads/stores only when all incoming paths agree.

    Facts mean a register equals a currently initialized aligned private
    word or a previously successful exact external read. Track several
    registers at once. At forward joins intersect every incoming fact;
    loops, calls, opaque instructions and linked proof regions are barriers.
    Input reads survive disjoint private writes, and private facts survive
    proved input-region stores. No computation or guard is reordered.
    """
    if c.verify_all or getattr(c, "leaves", None) or getattr(c, "outlining", False):
        return
    # Require direct symbolic branches before touching the instruction stream.
    if any(op in BRANCH and off not in c.labels and off not in c.failures.values()
           for op, _, _, off, _, _ in c.insns):
        return
    code = c.insns
    external, writes = input_accesses(c)
    external |= external_reads(c)
    blocked = protected(c)
    # A private scalar may be equal on all incoming edges. A saved
    # account base also needs a visible dominating reload on the linked
    # path checked by retained_base. Equality alone cannot replace it.
    program = getattr(c, "p", None)
    bases = {a.slot for group in (getattr(program, "accounts", {}),
                                  getattr(program, "group", {}),
                                  getattr(c, "lookup_accounts", {}))
             for a in group.values() if a.slot is not None}
    failures = set(c.failures.values())
    backward = {c.labels[off] for pc, (op, _, _, off, _, _) in enumerate(code)
                if op in BRANCH and off in c.labels and c.labels[off] <= pc}
    facts, incoming, erase = set(), {}, set()
    # A fact is (reg, region, base, byte offset, opcode). Base is meaningful
    # only for a successful external read. Frame words always use r10.
    reachable = True

    def kill(reg):
        nonlocal facts
        facts = {f for f in facts if f[0] != reg and not (f[1] == "input" and f[2] == reg)}
    def edge(target):
        if target not in incoming:
            incoming[target] = facts.copy()
        else:
            incoming[target].intersection_update(facts)

    for pc, (op, d, src, off, imm, _) in enumerate(code):
        if pc in incoming:
            facts = facts & incoming[pc] if reachable else incoming[pc]
            reachable = True
        if pc in backward:
            facts.clear()
            reachable = True
        if not reachable:
            continue
        if pc in blocked:
            facts.clear()
        if op in BRANCH:
            if off not in failures and c.labels[off] > pc:
                edge(c.labels[off])
            if op == 5:
                facts.clear()
                reachable = False
            continue
        if pc in blocked:
            continue
        if op == LOAD[8] and src == FP and d != FP and word(off):
            f = (d, "frame", FP, off, LOAD[8])
            if f in facts and off not in bases:
                erase.add(pc)
            else:
                kill(d)
                facts.add(f)
        elif op in READ and pc in external and d != src and d != FP:
            f = (d, "input", src, off, op)
            if f in facts:
                erase.add(pc)
            else:
                kill(d)
                facts.add(f)
        elif op == STORE[8] and d == FP and word(off):
            f = (src, "frame", FP, off, LOAD[8])
            if f in facts:
                erase.add(pc)
            else:
                facts = {x for x in facts if not (x[1] == "frame" and x[3] == off)}
                facts.add(f)
        elif op in WRITE:
            if pc in writes:
                facts = {f for f in facts if f[1] == "frame"}
            else:
                facts.clear()
        elif op == 0xbf and d != FP:
            if d != src:
                old = [f for f in facts if f[0] == src and not (f[1] == "input" and f[2] == d)]
                kill(d)
                facts.update((d, *f[1:]) for f in old)
        else:
            uses, defs = effects(op, d, src, off)
            if uses == ALL or defs & (1 << FP) or op == 0x95:
                facts.clear()
            elif defs & (1 << d):
                kill(d)
    if erase:
        compact(c, erase)


def register_only_ratio_calls(c):
    """Derive a narrow call effect from the emitted internal machine body.

    Only the compiler-owned exact ratio leaf is eligible. Emit it with the
    same active policy on a separate assembler state; any load, store,
    syscall, nested call, unknown opcode, or FP mutation rejects the summary.
    The caller's registers are still treated conservatively as live.
    """
    if (not c.ratios or c.verify_all or getattr(c, "outlining", False)
            or getattr(c, "leaves", None)):
        return set()
    from copy import copy
    from .ratio import ratio, checked_words
    if not checked_words(c):
        return set()
    probe = copy(c)
    probe.insns, probe.labels, probe.failures = [], {}, {}
    probe.repeat_bounds, probe.sections = {}, []
    probe.unique = 0
    ratio(probe)
    allowed = ARITH | BRANCH | {0, 0xb7, 0x18, 0xbf, 0xbc, 0x95, 0x67, 0x77, 0x6f, 0x7f}
    if any(op not in allowed or (op not in BRANCH and op not in (0, 0x95) and d == FP)
           or (op in BRANCH and off not in probe.labels and off != "bad_ratio")
           for op, d, s, off, imm, text in probe.insns):
        return set()
    # The shared error epilogue is a literal status and exit (ratio.append).
    return {pc for pc, row in enumerate(c.insns)
            if row[:5] == (0x85, 0, 1, 0, 0) and row[5] == "local ratio"}


def retire_dead_call_spills(c):
    """Do not retain private spills solely for a proved register-only call."""
    calls = register_only_ratio_calls(c)
    if not calls:
        return
    outside = external_reads(c)
    live = liveness(c, outside, calls)
    if live is None:
        return
    blocked = protected(c)
    dead = {pc for pc, (op, d, _, off, _, _) in enumerate(c.insns)
            if op == STORE[8] and d == FP and word(off) and pc not in blocked
            and not live[pc + 1] & word(off)}
    if dead:
        compact(c, dead)


def allocate(c):
    """Keep private values in the reload register where its interval is free."""
    # Checked ratio calls are still symbolic here. They observe all registers
    # and the frame in effects(), and link() computes their PCs after compaction.
    if c.ratios and not (c.typed_integers and c.typed_ranges):
        return
    if getattr(c, "leaves", None) or c.verify_all:
        return
    live = liveness(c)
    if live is None:
        return
    code = c.insns
    joins = set(c.labels.values())
    barriers = protected(c)
    failures = set(c.failures.values())
    skip = set()
    # Disjoint intervals let us validate each rewrite against the original
    # liveness map. Do not change the order of evaluation or any guard.
    start = 0
    for pc, (op, d, s, off, _, _) in enumerate(code):
        if pc in joins:
            start = pc
        if pc in barriers:
            start = pc + 1
            continue
        if op == STORE[8] and d == FP and word(off) and not live[pc + 1] & word(off):
            skip.add(pc)
            start = pc + 1
            continue
        if op == LOAD[8] and s == FP and word(off) and not live[pc + 1] & word(off):
            # Walk back to the unique reaching store. The only side exits
            # allowed here are terminal error labels, which return a literal.
            for j in range(pc - 1, max(start - 1, pc - 17), -1):
                inner, a, b, delta, k, _ = code[j]
                if inner == STORE[8] and a == FP and delta == off:
                    if b == d:
                        skip.update((j, pc))
                    else:
                        code[j] = (0xbf, d, b, 0, 0, f"mov r{d}, r{b}")
                        skip.add(pc)
                        if j > start:
                            prev, target, src, disp, imm, text = code[j - 1]
                            if (target == b and not live[j + 1] & (1 << b)
                                    and prev in (READ | {0xb7, 0xbf})):
                                listing = text.replace(f" r{b},", f" r{d},", 1)
                                code[j - 1] = (prev, d, src, disp, imm, listing)
                                skip.add(j)
                    start = pc + 1
                    break
                if inner == 0x95 or (inner in BRANCH and delta not in failures):
                    break
                uses, defs = effects(inner, a, b, delta)
                if (uses | defs) & ((1 << d) | word(off)) or inner in WRITE:
                    break
    if skip:
        compact(c, skip)
    if getattr(c, "register_alloc", False) and getattr(c, "typed_ranges", False):
        reuse_words(c)
        reuse_predicates(c)
        # Changing literal placement before outlining can move calls
        # onto short paths even when this pass only deletes instructions.
        if getattr(c, "reuse_literals", False) and not getattr(c, "outlining", False):
            reuse_literals(c)
        # Local spill deletion can change the selected shared regions and
        # move calls onto short paths. Preserve the input to that selection.
        if getattr(c, "typed_integers", False) and not getattr(c, "outlining", False):
            retire_private(c)
            retain_reads(c)
        if getattr(c, "scalar_cleanup", False):
            forward_private_words(c)
            cleanup_scalar_registers(c)
            reaching_words(c)
            retire_dead_call_spills(c)
            cleanup_scalar_registers(c)
