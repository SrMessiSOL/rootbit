"""Count physical sBPF slots in a canonical Rootbit ELF, independently of CU.

Pass the layout captured by bundle(..., _layout=[]) for a byte partition.
The caller supplies the labels. Only direct r10 accesses count as stack
operations. Indirect accesses, including rebased helper frames, stay in
the other memory categories. This measures code size, not data volume.
"""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from struct import iter_unpack
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rb.sbpf import FP, LOAD, STORE, elf


CATEGORIES = ("stack_loads", "stack_stores", "other_loads", "other_stores",
              "local_calls", "syscalls", "other_slots")
HEADER = len(elf(b""))


def counts(code, start, end):
    result = dict.fromkeys(CATEGORIES, 0)
    high = False
    for pc, (op, regs, off, imm) in enumerate(iter_unpack("<BBhi", code[start*8:end*8]), start):
        dst, src = regs & 15, regs >> 4
        if high:
            if op or regs or off:
                raise ValueError("invalid high word")
        elif op == 0:
            raise ValueError("orphan high word")
        high = op == 0x18
        if op in LOAD.values():
            key = "stack_loads" if src == FP else "other_loads"
        elif op in STORE.values():
            key = "stack_stores" if dst == FP else "other_stores"
        elif op == 0x85:
            if regs not in (0, 16) or off:
                raise ValueError("unexpected call encoding")
            target = (pc + 1 + imm) * 8
            if src and (not 0 <= target < len(code) or not code[target]):
                raise ValueError("invalid relative call target")
            key = "local_calls" if src else "syscalls"
        else:
            key = "other_slots"
        result[key] += 1
    if high:
        raise ValueError("truncated or split immediate")
    return dict(result, slots=end-start, text_bytes=(end-start)*8,
                stack_bytes=(result["stack_loads"] + result["stack_stores"]) * 8)


def profile(image, layout=None):
    """Return static totals and optional contiguous, half-open text regions."""
    if not isinstance(image, bytes) or len(image) <= HEADER or (len(image) - HEADER) % 8:
        raise ValueError("expected a nonempty aligned Rootbit ELF")
    code = image[HEADER:]
    if elf(code) != image:
        raise ValueError("unexpected ELF header or segment")
    size = len(code) // 8
    if layout is None:
        total, regions = counts(code, 0, size), []
    else:
        if not isinstance(layout, (list, tuple)):
            raise ValueError("expected a linker layout")
        total, regions, seen, cursor = Counter(), [], set(), 0
        for item in layout:
            if not isinstance(item, (list, tuple)) or len(item) != 3:
                raise ValueError("expected a named slot interval")
            name, start, end = item
            if (not isinstance(name, str) or not name or name in seen
                    or type(start) is not int or type(end) is not int
                    or not cursor == start <= end <= size):
                raise ValueError("invalid linker region")
            row = counts(code, start, end)
            total.update(row)
            regions.append(dict(row, name=name, start_slot=start, end_slot=end))
            seen.add(name)
            cursor = end
        if cursor != size:
            raise ValueError("incomplete linker layout")
    return dict(total, elf_bytes=len(image), header_bytes=HEADER,
                sha256=sha256(image).hexdigest(), regions=regions)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    print(json.dumps(profile(args.image.read_bytes()), indent=2))
