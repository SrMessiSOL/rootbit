"""Attribute measured instruction counts in the two pinned reserve implementations."""
from hashlib import sha256
import json
from pathlib import Path
from struct import Struct, pack_into, unpack_from
import sys

from scale.matrix import lending as ledger


WORD = Struct("<BBhi")
PROBE = WORD.pack(0xbf, 0x11, 0, 0)  # mov64 r1, r1


class Image:
    """One executable load segment, with an optional separate read-only prefix."""

    def __init__(self, raw):
        self.raw = raw
        entry = unpack_from("<Q", raw, 24)[0]
        phoff, shoff, flags, ehsize, entsize, n = unpack_from("<QQIHHH", raw, 32)
        assert raw[:7] == b"\x7fELF\x02\x01\x01"
        assert (phoff, shoff, flags, ehsize, entsize) == (64, 0, 3, 64, 56)
        headers = {64+56*i: unpack_from("<IIQQQQQQ", raw, 64+56*i) for i in range(n)}
        print("ELF", len(raw), sha256(raw).hexdigest(), entry, headers, flush=True)
        (self.ph, seg), = [(p, h) for p,h in headers.items() if h[:2] == (1, 1)]
        self.offset = seg[2]
        self.text = raw[self.offset:]
        assert self.offset >= phoff + n*entsize and len(self.text) % 8 == 0
        assert seg[3:7] == (1 << 32, 1 << 32, len(self.text), len(self.text))
        for p, h in headers.items():
            if p != self.ph and h[0] == 1:
                assert h[1] == 4 and h[2]+h[5] <= self.offset
        self.entry, rem = divmod(entry - (1 << 32), 8)
        self.code, self.jumps, self.edges = {}, {}, {}
        pc = 0
        while pc * 8 < len(self.text):
            op, regs, off, imm = self.code[pc] = WORD.unpack_from(self.text, pc * 8)
            size = 2 if op == 0x18 else 1
            if size == 2:
                assert self.text[8*pc+8:8*pc+12] == bytes(4)
            assert op not in (0, 0x8d), (pc, hex(op))
            dest = set() if op in (5, 0x95) else {pc+size}
            if op == 0x85:
                assert regs == 0x10 and off == 0, (pc, regs, imm)
                self.jumps[pc] = pc + 1 + imm
                if pc + 1 == len(self.text) // 8:
                    # The stripped Rust panic stub ends in a call to
                    # the preceding jump-to-self. There is no return
                    # edge beyond the last instruction in the segment.
                    assert imm == -2 and self.code[pc-1] == (5, 0, -1, 0)
                    dest.clear()
                dest.add(self.jumps[pc])
            elif op & 7 in (5, 6) and op != 0x95:
                assert op == 5 or op >> 4 in (1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13)
                self.jumps[pc] = pc + 1 + off
                dest.add(self.jumps[pc])
            self.edges[pc] = dest
            pc += size
        assert rem == 0 and self.entry in self.code
        assert all(t in self.code for dest in self.edges.values() for t in dest)
        assert self.insert([]) == raw

    def insert(self, pcs, copies=1):
        """Land on the first probe, then execute the original word or LDDW pair."""
        selected = set(pcs)
        assert selected <= self.code.keys()
        final, at = {}, 0
        for pc in self.code:
            final[pc] = pc + at
            at += copies * (pc in selected)
        buf = bytearray(self.raw[:self.offset])
        pack_into("<Q", buf, 24, (1 << 32) + final[self.entry] * 8)
        size = len(self.text) + at * 8
        pack_into("<QQ", buf, self.ph + 32, size, size)
        for pc, (op, regs, off, imm) in self.code.items():
            assert len(buf) == self.offset + 8*final[pc]
            if pc in selected:
                buf.extend(PROBE * copies)
            here = (len(buf) - self.offset) // 8
            if op == 0x85:
                imm = final[self.jumps[pc]] - here - 1
            elif pc in self.jumps:
                off = final[self.jumps[pc]] - here - 1
            buf.extend(WORD.pack(op, regs, off, imm))
            if op == 0x18:
                buf.extend(self.text[8*pc+8:8*pc+16])
        # Independently remove all probes and invert all changed offsets.
        original = {new: old for old, new in final.items()}
        restored = bytearray()
        for pc, start in final.items():
            i = self.offset + start * 8
            if pc in selected:
                assert buf[i:i+8*copies] == PROBE * copies
                i += 8 * copies
            op, regs, off, imm = WORD.unpack_from(buf, i)
            if op == 0x85:
                imm = original[(i-self.offset)//8 + 1 + imm] - pc - 1
            elif pc in self.jumps:
                off = original[(i-self.offset)//8 + 1 + off] - pc - 1
            restored.extend(WORD.pack(op, regs, off, imm))
            if op == 0x18:
                restored.extend(buf[i+8:i+16])
        assert restored == self.text and len(buf) == self.offset + size
        return bytes(buf)

    def cycles(self):
        # Strongly connected components separate loops from ordinary backward jumps.
        reverse = {pc: set() for pc in self.code}
        for pc, dest in self.edges.items():
            for t in dest:
                reverse[t].add(pc)
        visited, order = set(), []

        def visit(pc):
            if pc not in visited:
                visited.add(pc)
                for t in self.edges[pc]:
                    visit(t)
                order.append(pc)

        visit(self.entry)
        remaining = set(visited)
        for pc in reversed(order):
            if pc not in remaining:
                continue
            group, todo = set(), [pc]
            while todo:
                i = todo.pop()
                if i in remaining:
                    remaining.remove(i)
                    group.add(i)
                    todo.extend(reverse[i])
            if len(group) > 1:
                starts = {i for i in group if (reverse[i] & visited) - group or i == self.entry}
                assert len(starts) == 1, starts
                yield starts.pop(), group


def expected_calls(histories):
    """Count calls from source preconditions and the independent rational ledger."""
    for h in histories:
        state = ledger.records(h)
        for calls in h.steps:
            counts = dict(rate=0, output=0, rust_rate=0, rust_output=0, deposit=0, redeem=0)
            pending = state
            for c in calls:
                pool = pending[ledger.POOL]
                available, = unpack_from("<Q", pool, 8)
                borrowed = int.from_bytes(pool[16:32], "little")
                supply, = unpack_from("<Q", pool, 32)
                failure = None
                try:
                    pending = ledger.transition(pending, c)
                except ledger.Reject as exc:
                    failure = exc.args[0]
                if failure == 3 or failure in range(6460, 6466):
                    break
                rate = ledger.WAD
                if supply:
                    n = supply * ledger.WAD**2
                    d = available * ledger.WAD + borrowed
                    rate = n // d
                    counts["rate"] += 1
                    counts["rust_rate"] += rust_rounds(n, d)
                if rate:
                    n, d = (c.amount * ledger.WAD, rate) if c.op else (c.amount * rate, ledger.WAD)
                    counts["output"] += 1
                    counts["rust_output"] += rust_rounds(n, d)
                    counts["redeem" if c.op else "deposit"] += rust_rounds(n, d)
                if failure is not None:
                    break
            else:
                state = pending
            yield counts


def rust_rounds(n, d):
    assert 0 < d and n // d < 1 << 128
    if max(n, d) < 1 << 64:
        return 0
    return 128 if n // d >= 1 << 64 else 64

def profile(out, data, name, file, histories, counts):
    image = Image((out / file).read_bytes())
    rows = data["cases"]
    assert sha256(image.raw).hexdigest() == data["builds"][name]["sha256"]
    totals = [row["cu"][name] for row in rows]
    record = dict(profile=name, elf=data["builds"][name]["sha256"], variants=[], cycles=[], cu=totals)
    zeros = [0] * len(rows)

    def probe(tag, pcs, copies=1):
        raw = image.insert(pcs, copies)
        receipts = (x for h in histories for x in ledger.replay(h, raw))
        diff = []
        for row, (receipt, cost) in zip(rows, receipts, strict=True):
            assert receipt == {k: v for k, v in row.items() if k != "cu"}
            diff.append(cost - row["cu"][name])
        assert min(diff) >= 0
        record["variants"].append(dict(tag=tag, pcs=sorted(pcs), copies=copies,
                                       sha256=sha256(raw).hexdigest(), delta=diff))
        return diff

    def measure(tag, pcs):
        # Split dense regions to stay inside the transaction's original budget.
        parts = 1 if name == "rust" else 8
        groups = [sorted(pcs)[i::parts] for i in range(parts)]
        probes = [probe(f"{tag}-{i}", group) for i, group in enumerate(groups) if group]
        return [sum(v) for v in zip(*probes, strict=True)] if probes else zeros.copy()

    calls = [r["instructions"] if r["failed_at"] is None else r["failed_at"]+1 for r in rows]
    assert probe("entry", [image.entry]) == calls
    assert probe("double-entry", [image.entry], 2) == [2*x for x in calls]
    wanted = {key: [c["rust_"+key] if name == "rust" else 128*c[key] for c in counts]
              for key in ("rate", "output")}
    # LLVM may inline separate copies for the two conversion directions.
    # Each must match its independent sequence over all transactions.
    if name == "rust":
        for side in ("deposit", "redeem"):
            wanted[side] = [c[side] for c in counts]
            assert sum(wanted[side]) > 0
    regions = {}
    for pc, group in image.cycles():
        hits = probe(f"entry-{pc}", [pc])
        matches = [key for key, vector in wanted.items() if vector == hits]
        print(name, "loop", pc, len(group), "visits", sum(hits), hits[:8], matches, flush=True)
        record["cycles"].append(dict(entry=pc, pcs=sorted(group), hits=hits, roles=matches))
        if matches:
            key, = matches
            assert key not in regions
            regions[key] = group
            if name != "rust":
                latch, = [i for i in group if image.jumps.get(i) == pc]
                op, regs, _, limit = image.code[latch]
                assert (op, regs, limit) == (0xa5, 2, 128)
                assert probe("latch-"+key, [latch]) == hits
    if "deposit" in regions or "redeem" in regions:
        assert set(regions) == {"rate", "deposit", "redeem"}
        regions["output"] = regions.pop("deposit") | regions.pop("redeem")
    assert set(regions) == {"rate", "output"}, (name, wanted)
    assert not regions["rate"] & regions["output"]
    loops = regions["rate"] | regions["output"]
    regions["other"] = set(image.code) - loops
    for key, group in regions.items():
        record[key] = measure(key, group)
        print(name, key, "total CU", sum(record[key]), flush=True)
    stack = {i for i in loops if (image.code[i][0] in (0x79, 0x71, 0x69, 0x61)
                                and image.code[i][1] >> 4 == 10) or
             (image.code[i][0] in (0x7b, 0x73, 0x6b, 0x63) and image.code[i][1] & 15 == 10)}
    record["loop_frame_accesses"] = measure("stack", stack)
    for i, cu in enumerate(totals):
        observed = sum(record[key][i] for key in regions)
        assert observed == cu, (name, i, "unaccounted CU", cu, observed)
        assert record["loop_frame_accesses"][i] <= record["rate"][i] + record["output"][i]
    (out / f"profile-{name}.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def main(out):
    if not __debug__:
        raise RuntimeError("enable assertions for metering checks")
    sys.setrecursionlimit(10000)
    data = json.loads((out / "comparison.json").read_text())
    histories = list(ledger.histories(data["max_batch"]))
    rows = data["cases"]
    counts = list(expected_calls(histories))
    assert len(counts) == len(rows) == 48
    assert {(bool(c["rate"]), bool(c["output"])) for c in counts} == {
        (False, False), (True, False), (False, True), (True, True)}
    assert [sum(r["cu"][k] for r in rows) for k in ("bounded", "rust")] == [3991975, 332220]
    results = {key: profile(out, data, key, file, histories, counts)
               for key, file in (("bounded", "bounded.so"), ("rust", "reserve.so"))}
    print("\n### Matched reserve ledger divisions\n")
    print("| Profile | Sample | CU | Rate loop | Output loop | Other | Stack in loops |")
    print("|---|---|---:|---:|---:|---:|---:|")
    summary = []
    for subset, indices in (("all", range(len(rows))),
                            ("without 22-call batches", [i for i,r in enumerate(rows) if r["instructions"] != 22]),
                            ("success", [i for i,r in enumerate(rows) if r["error"] is None]),
                            ("reject", [i for i,r in enumerate(rows) if r["error"] is not None])):
        by_profile = {}
        for name, record in results.items():
            entry = {k: sum(record[k][i] for i in indices)
                     for k in ("cu", "rate", "output", "other", "loop_frame_accesses")}
            print(
                "| " + " | ".join(map(str, (name, subset, *entry.values()))) + " |")
            by_profile[name] = entry
        delta = {k: by_profile["bounded"][k] - by_profile["rust"][k] for k in by_profile["rust"]}
        summary.append(dict(sample=subset, cases=len(indices), totals=by_profile, delta=delta,
                            loop_share=(delta["rate"]+delta["output"]) / delta["cu"]))
    print("\nRate and output calls", sum(c["rate"] for c in counts), sum(c["output"] for c in counts))
    for s in summary:
        print(s["sample"], "loop difference as share of CU gap", f'{s["loop_share"]:.3%}')
    (out / "division-summary.json").write_text(json.dumps(
        dict(summary=summary, calls=counts, cases=rows), indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
