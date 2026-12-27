"""Share large checked regions in a dispatch bundle using relative sBPF calls.

Only operate on fully typed entries, before final relocation. Preserve the
caller's frame by passing a rebased pointer in r1. A successful call restores
r0 and r1, including a live input pointer. Any written r2..r9 travel through
private spill slots. A failure returns the exact status and exits the handler.
"""
from collections import defaultdict
from dataclasses import dataclass
from struct import pack, unpack_from
from .sbpf import ALU, JUMPS, LOAD, STORE, FP, Assembler
from .language import check

MIN = 96
WINDOW = 16
BRANCH = {5} | set(JUMPS.values()) | {x + 8 for x in JUMPS.values()}
PURE = {0, 0x18, 0xb7, 0xbf} | set(ALU.values()) | {x + 8 for x in ALU.values()}


@dataclass
class Body:
    c: object
    keys: list
    stack: list
    edges: list
    errors: dict


def describe(c):
    keys, stack, edges = [], [], []
    errors = {label: status for status, label in c.failures.items()}
    if 0 in c.failures:
        return None
    for pc, (op, d, s, off, k, _) in enumerate(c.insns):
        if (op & 7 == 5 and op not in BRANCH and op not in (0x85, 0x95)
                or isinstance(off, str) and op not in BRANCH):
            return None  # never relocate an unfamiliar control transfer
        if op == 0x85 and s != 0:
            return None  # existing native calls have their own relocation pass
        slot = None
        if op in BRANCH:
            if off not in c.labels:
                return None
            if off in errors:
                off = ("fail", errors[off])
            else:
                dst = c.labels[off]
                edges.append((pc, dst))
                off = ("jump", dst - pc, c.repeat_bounds.get(pc))
        if (op in LOAD.values() and s == FP) or (op in STORE.values() and d == FP):
            slot, off = off, None
        # No call, indirect control transfer, address-taking, raw stores through
        # account pointers, input-pointer use, or unknown instructions.
        ok = op in PURE or op in BRANCH or op in LOAD.values() or (op in STORE.values() and d == FP)
        if op and op != 5:
            ok &= d >= 2 and (d < FP or op in STORE.values())
            if op in LOAD.values() or op in STORE.values() or (op & 8 and op != 0x18):
                ok &= s >= 2 and (s < FP or op in LOAD.values())
        if slot is not None:
            ok &= -c.peak <= slot <= -8 and slot % 8 == 0
        keys.append((op, d, s, off, k) if ok else None)
        stack.append(slot)
    # A caller must retain the complete physical write, including its
    # offset, guard and RHS. Mark every slot as a barrier before choosing
    # anchors or extending runs, even when only one side has a write.
    for first, following in getattr(c, "write_sections", ()):
        check(0 <= first < following < len(c.sections), "missing write section")
        lo, hi = c.sections[first][1], c.sections[following][1]
        check(0 <= lo < hi <= len(keys), "invalid write interval")
        keys[lo:hi] = [None] * (hi - lo)
    return Body(c, keys, stack, edges, errors)


def anchors(body):
    """Only unique seeds can start a match. Compare all operands again later."""
    seen = {}
    for i in range(len(body.keys) - WINDOW + 1):
        window = tuple(body.keys[i:i + WINDOW])
        if None in window:
            continue
        seen[window] = i if window not in seen else None
    return seen


def candidates(keys, info, rank):
    """Use common unique windows as a scheduling hint, never as a proof."""
    cache = {}
    for index, left in enumerate(keys):
        if not rank:
            yield left, [(key, None) for key in keys[index + 1:index + 5]]
            continue
        # Bound both cache residency and pair scoring on large tables.
        # No hash values participate in ordering or equality decisions.
        group = keys[index:index + 65]
        for key in group:
            if key not in cache:
                cache[key] = {s: pc for s, pc in anchors(info[key]).items() if pc is not None}
        a = cache.pop(left)
        scores = [(len(a.keys() & cache[key].keys()), i) for i, key in enumerate(group[1:], 1)]
        yield left, [(group[i], (a, cache[group[i]]))
                     for score, i in sorted(scores, reverse=True)[:10] if score >= 32]


def runs(left, right, seeds=None):
    a, b = seeds if seeds is not None else (anchors(left), anchors(right))
    shifts = defaultdict(int)
    for key, i in a.items():
        j = b.get(key)
        if i is not None and j is not None:
            shifts[j - i] += 1
    # Bound work even for inputs with many unrelated common substrings.
    for shift in sorted(shifts, key=shifts.get, reverse=True)[:16]:
        start = max(-shift, 0)
        stop = min(len(left.keys), len(right.keys) - shift)
        bias = None
        for i in range(start, stop + 1):
            j = i + shift
            same = i < stop and left.keys[i] is not None and left.keys[i] == right.keys[j]
            delta = None
            if same and left.stack[i] is not None:
                delta = right.stack[j] - left.stack[i]
            if not same or (bias is not None and delta is not None and bias != delta):
                if i - start >= MIN:
                    yield start, i, shift, bias or 0
                start = i if same else i + 1
                bias = None
            if delta is not None:
                bias = delta


def closed(left, right, lo, hi, shift, minimum=MIN):
    """Split at unmatched edges. A loop may re-enter only at the first slot."""
    pending = [(lo, hi)]
    while pending:
        a, b = pending.pop()
        if b - a < minimum:
            continue
        if left.keys[a][0] == 0:
            a += 1
        if left.keys[b - 1][0] == 0x18:
            b -= 1
        for body, offset in ((left, 0), (right, shift)):
            for src, dst in body.edges:
                i, j = src - offset, dst - offset
                if a <= i < b and not a <= j <= b:
                    pending.extend(((a, i), (i + 1, b)))
                    break
                if not a <= i < b and a < j < b:
                    pending.extend(((a, j), (j, b)))
                    break
            else:
                continue
            break
        else:
            if b - a >= minimum:
                yield a, b


def procedure(body, start, end, spill, needed=-1):
    f = Assembler()
    outputs = set()
    for i in range(start, end):
        op, d, s, off, k, text = body.c.insns[i]
        f.mark(str(i))
        if op in BRANCH:
            if off in body.errors:
                off = f.error(body.errors[off])
            else:
                target = body.c.labels[off]
                check(start <= target <= end, "invalid outlined edge")
                off = str(target)
                if i in body.c.repeat_bounds:
                    f.repeat_bounds[len(f.insns)] = body.c.repeat_bounds[i]
        elif op in STORE.values():
            d = 1
        elif op:
            outputs.add(d)
            if s == FP:
                s = 1
        f.emit(op, d, s, off, k, text)
    f.mark(str(end))
    saves = {r: spill - r * 8 for r in sorted(outputs) if needed & (1 << r)}
    for reg, off in saves.items():
        f.store(1, off, reg)
    return f.link()[0], saves, bool(f.failures)


def call(c, bias, saves, live=-1, *, check_status=True):
    a = Assembler()
    if live & 1:
        a.store(FP, -c.peak - 8, 0)
    if live & 2:
        a.store(FP, -c.peak - 16, 1)
    a.pointer(1, FP, bias)
    pc = len(a.insns)
    a.emit(0x85, src=1)
    if check_status:
        a.branch("==", 0, 0, "ok")
        a.emit(0x95)
        a.mark("ok")
    for reg, off in saves.items():
        if live & (1 << reg):
            a.load(reg, FP, off + bias)
    if live & 2:
        a.load(1, FP, -c.peak - 16)
    if live & 1:
        a.load(0, FP, -c.peak - 8)
    return a.encode_linked()[0], pc


def rewrite(body, sites, base, total, retained=None):
    """Translate every original edge, including forward branches over a call."""
    c, remap, code, pending = body.c, {}, bytearray(), []
    pc = 0
    while pc < len(c.insns):
        at = len(code) // 8
        remap[pc] = at
        if pc in sites:
            pc, stub, site, target = sites[pc]
            code.extend(stub)
            rel = total + target - (base + at + site) - 1
            check(-(1 << 31) <= rel < (1 << 31), "outlined call out of range")
            code[(at + site)*8+4:(at + site)*8+8] = pack("<i", rel)
            continue
        # A replaced region starts with a call stub. Only unchanged words
        # belong in the proof map, including branches with relocated offsets.
        if retained is not None:
            retained[pc] = at
        op, d, s, off, k, _ = c.insns[pc]
        if op in BRANCH:
            pending.append((at, c.labels[off]))
            off = 0
        code.extend(pack("<BBhI", op, d | s << 4, off, k & 0xffffffff))
        pc += 1
    for at, target in pending:
        check(target in remap, "entry inside outlined region")
        delta = remap[target] - at - 1
        check(-32768 <= delta <= 32767, "relocated branch out of range")
        code[at*8+2:at*8+4] = pack("<h", delta)
    return bytes(code)


def repeated(info, keys, sites, width):
    """Index fixed windows, including duplicates within one handler.

    Stack offsets relative to the first access are part of the key.
    Only consider statement boundaries to bound the index. Recheck
    closed control flow independently for each prospective caller.
    """
    matches = defaultdict(list)
    for key in keys:
        body = info[key]
        available = body.keys.copy()
        for start, (end, *_) in sites[key].items():
            available[start:end] = [None] * (end - start)
        for pc in dict.fromkeys(i for _, i in body.c.sections):
            end = pc + width
            if end > len(available) or available[pc] is None:
                continue
            words = tuple(available[pc:end])
            if None in words or words[0][0] == 0 or words[-1][0] == 0x18:
                continue
            slots = [s for s in body.stack[pc:end] if s is not None]
            base = slots[0] if slots else 0
            shape = tuple(s - base for s in slots)
            matches[words, shape].append((key, pc, base))
    for members in matches.values():
        if len(members) > 1:
            yield members


def within_call_budget(width, stub, saves, extra=0):
    """Estimate extra slots executed on a successful call.

    The stub skips one error exit. The callee stores the union of live
    outputs and finishes with two return instructions. Require at most
    one extra instruction per four original slots on the full path.
    """
    return 4 * (len(stub) // 8 + 1 + len(saves) + extra) <= width


def closed_suffix(fn):
    """One candidate per complete procedure. No branches back into the prefix."""
    size = len(fn) // 8
    split = next((i for i in range(size) if fn[8*i] in BRANCH), size)
    if not split or size-split < 48:
        return None
    # A numeric guard can start with an index reload. Keep them together.
    if fn[(split-1)*8] == 0x79:
        split -= 1
    if not split:
        return None
    for pc in range(split, size):
        if fn[8*pc] in BRANCH:
            delta, = unpack_from("<h", fn, 8*pc+2)
            if not split <= pc+1+delta < size:
                return None
    return fn[8*split:]


def nest_suffixes(tail, candidates, sites, entries):
    """Share byte-identical closed suffixes once, without a new spill area.

    All source procedures are call-free. Their straight-line prefixes
    preserve r1, the suffix writes live outputs through r1 and the caller
    immediately returns the status in r0. No continuation needs r2..r9.
    """
    groups = defaultdict(list)
    for offset, suffix in candidates.items():
        if suffix is not None:
            groups[suffix].append(offset)
    children = {suffix: None for suffix, members in groups.items() if len(members) >= 2}
    if not children:
        return tail
    offsets, calls, out = {}, [], bytearray()
    ends = list(candidates)[1:] + [len(tail)//8]
    for (pos, suffix), end in zip(candidates.items(), ends, strict=True):
        offsets[pos] = len(out)//8
        if suffix in children:
            out.extend(tail[8*pos:8*end-len(suffix)])
            calls.append((len(out)//8, suffix))
            out.extend(pack("<BBhi", 0x85, 1 << 4, 0, 0))
            out.extend(pack("<BBhi", 0x95, 0, 0, 0))
        else:
            out.extend(tail[8*pos:8*end])
    for suffix in children:
        children[suffix] = len(out)//8
        out.extend(suffix)
    for pc, suffix in calls:
        distance = children[suffix]-pc-1
        check(0 < distance < 1 << 31, "nested call out of range")
        out[8*pc+4:8*pc+8] = pack("<i", distance)
    for items in sites.values():
        for start, (end, stub, index, target) in items.items():
            items[start] = end, stub, index, offsets[target]
    if entries is not None:
        entries[:] = [*offsets.values(), *children.values()]
    return out


def compact_callers(keys, compiled, bodies, sites):
    """Freeze selection and all call boundaries before shortening callers."""
    from .registers import reuse_literals
    for key in keys:
        c = compiled[key]
        if (not getattr(c, "reuse_literals", False) or not c.register_alloc or not c.typed_ranges
                or c.verify_all or c.fixed_store_checks):
            continue
        # The unrelocated instruction stream must still describe the whole
        # handler. Native tails and unsupported control transfers stay out.
        if c.encode_linked()[0] != bodies[key]:
            continue
        frozen = set()
        for start, (end, *_) in sites[key].items():
            frozen.update(range(max(0, start - 1), end + 1))
        positions = reuse_literals(c, frozen=frozen)
        if positions is None:
            continue
        remapped = {}
        for start, (end, stub, pc, target) in sites[key].items():
            check(positions[end] - positions[start] == end - start, "changed shared interval")
            remapped[positions[start]] = positions[end], stub, pc, target
        sites[key] = remapped
        bodies[key] = c.encode_linked()[0]


def share_regions(compiled, bodies, *, retained=None, repeats=False, match_by_content=False,
                  entries=None, nested=False):
    """Share only closed regions at nonoverlapping sites. Nothing selects a particular source."""
    if len(compiled) < 2 and not repeats:
        return b""
    info = {key: describe(c) for key, c in compiled.items()}
    keys = [k for k in compiled if info[k] is not None]
    from .registers import liveness
    live = {k: liveness(compiled[k]) for k in keys if getattr(compiled[k], "register_alloc", False)}
    sites = defaultdict(dict)
    tail = bytearray()
    suffixes = {}
    def free(key, lo, hi):
        return all(hi <= start or lo >= end for start, (end, *_) in sites[key].items())

    def emit(a, x, y, group):
        spill = -max(compiled[k].peak + bias for k, _, bias in group) - 16
        if spill - 72 + min(bias for _, _, bias in group) < -4096:
            return
        # The shared epilogue must export every result needed by any
        # successor. Each stub restores only its own continuation's inputs.
        masks = [live[k][y + shift] if live.get(k) is not None else -1
                 for k, shift, _ in group]
        needed = 0
        for mask in masks:
            needed |= mask
        fn, saves, can_reject = procedure(a, x, y, spill, needed)
        calls = [(k, shift, *call(compiled[k], bias, saves, mask))
                 for (k, shift, bias), mask in zip(group, masks)]
        if len(fn) + sum(len(z[2]) for z in calls) >= (y - x) * 8 * len(group):
            return
        if any(getattr(compiled[k], "typed_ranges", False)
               and not within_call_budget(y - x, stub, saves) for k, _, stub, _ in calls):
            # Retain this region inline. Reserve the interval for the rest
            # of selection so a smaller overlapping call cannot replace it.
            for k, shift, _, _ in calls:
                sites[k][x+shift] = y+shift, None, None, None
            return
        # Keep selection conservative: do not create extra calls to exploit
        # the shorter stub. A closed call-free region without a failure edge
        # has exactly one normal return, the assembler's success epilogue.
        if not can_reject and all(getattr(compiled[k], "typed_ranges", False)
                                  for k, _, _ in group):
            calls = [(k, shift, *call(compiled[k], bias, saves, mask, check_status=False))
                     for (k, shift, bias), mask in zip(group, masks)]
        for k, shift, stub, pc in calls:
            sites[k][x+shift] = y+shift, stub, pc, len(tail) // 8
        if entries is not None:
            entries.append(len(tail) // 8)
        if nested:
            # The child adds a call and return. A shortened parent stub
            # has no error exit to subtract from the successful path.
            affordable = all(within_call_budget(y-x, stub, saves, extra=2 + int(not can_reject))
                             for _, _, stub, _ in calls)
            suffixes[len(tail)//8] = closed_suffix(fn) if affordable else None
        tail.extend(fn)

    # Keep matching bounded on very large dispatch tables. For each anchor,
    # try common prefixes across several consumers before private pairs.
    for left, partners in candidates(keys, info, match_by_content):
        a = info[left]
        regions = defaultdict(list)
        for right, seeds in partners:
            b = info[right]
            for lo, hi, shift, bias in runs(a, b, seeds):
                for x, y in closed(a, b, lo, hi, shift):
                    regions[x].append((y, right, shift, bias))
        for x, options in regions.items():
            for y in sorted({end for end, *_ in options}):
                if not free(left, x, y):
                    continue
                group = [(left, 0, 0)]
                for end, key, shift, bias in options:
                    if end < y or not free(key, x + shift, y + shift):
                        continue
                    if any(key == member for member, *_ in group):
                        continue
                    if end > y and next(closed(a, info[key], x, y, shift), None) != (x, y):
                        continue
                    group.append((key, shift, bias))
                if len(group) < 2:
                    continue
                # A short common prefix is not worth losing a larger pair.
                if any(end > y for end, *_ in options) and (
                    (len(group) - 1) * (y - x) <= max(end for end, *_ in options) - x
                ):
                    continue
                emit(a, x, y, group)
    if repeats:
        for width in (192, 96, 48):
            for members in repeated(info, keys, sites, width):
                group, ends = [], {}
                for key, pc, base in members:
                    end = pc + width
                    if pc < ends.get(key, 0) or not free(key, pc, end):
                        continue
                    body = info[key]
                    if next(closed(body, body, pc, end, 0, width), None) != (pc, end):
                        continue
                    if not group:
                        a, x, first = body, pc, base
                    group.append((key, pc - x, base - first))
                    ends[key] = end
                if len(group) >= 2:
                    emit(a, x, x + width, group)
    for key, items in sites.items():
        sites[key] = {start: site for start, site in items.items() if site[1] is not None}
    if not tail:
        compact_callers(keys, compiled, bodies, sites)
        return b""
    if nested:
        tail = nest_suffixes(tail, suffixes, sites, entries)
    compact_callers(keys, compiled, bodies, sites)
    total = sum(map(len, bodies.values())) // 8
    for items in sites.values():
        total -= sum(end - start - len(stub)//8 for start, (end, stub, _, _) in items.items())
    pos = 0
    for key in bodies:
        if sites[key]:
            mapping = None if retained is None else retained.setdefault(key, {})
            if mapping is not None:
                # Relative locations only. The independent interpreter checks
                # caller frames, transfers and the final callee instructions.
                info[key].c.shared_ranges = [
                    (first, last, len(stub)//8, call_pc, target)
                    for first, (last, stub, call_pc, target) in sorted(sites[key].items())]
            bodies[key] = rewrite(info[key], sites[key], pos, total, mapping)
        pos += len(bodies[key]) // 8
    check(pos == total, "dispatch relocation size mismatch")
    return bytes(tail)
