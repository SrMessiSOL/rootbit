# Direct checked word comparisons

## Expected behavior

In a checked program, `require demand <= stock else 901` should return 901
on insufficient stock, preserve earlier failures in source order and roll
back earlier stores. On success, `stock - demand` must be exact. A separate
meter program should select the appropriate output on either side of an
unsigned threshold, including equality. Both should use the existing syntax.

With typed ranges enabled, a branch or requirement whose only input is
an unobserved three-way order flag over two scalar words can test the
words directly. Remove the flag only if the complete lowering matches,
no other consumer observes it, and its operands are simple and unchanged.
Preserve checks on the operands, the success edge, original error codes,
source indices, and every dynamic write interval. Retain the old lowering
for signed or multiword ordering and unrecognized patterns.

Compare signed transactions with optimizations off and on for all six
comparison operators, each result of three-way ordering and unsigned
endpoints. Check success data, rollback, error order, serialized inputs,
fees, ELF bytes and CU. Review the finance corpus by operation, including
comparisons against the previous compiler with the same flags.

For a simple scalar comparison with a word in r2, materialize a literal
or load the right operand directly into r3. This must preserve the left
value and avoid a temporary store and reload. Across a sequence of
conditional branches, a previous input load can feed a later test only
when it survives every incoming path unchanged. A repeated immediate
assignment can also disappear across stores using that constant. Retain
loads across any potential memory modification, unknown effects, loop
entries and protected intervals.

## Why the previous path paid for the flag

The front end already emits direct scalar tests for some large bodies.
The ordinary checked binary IR still contains the three-way lowering.
The prior range analysis recovered its meaning when refining intervals
but left the comparisons, nested branches and mutable spill in place.
The new pass runs on that same physical IR with `typed_ranges=True`.
It checks all eight defining statements and the only consumer together.
An unsigned comparison of X with Y assigns 0 for X < Y, 2 for X > Y
and otherwise leaves 1. Testing the resulting flag partitions exactly
those three outcomes, so the equivalent direct relation is exact. A
name or literal can be read once here because neither the comparison
nor the local flag updates change either operand.

Original statement positions are kept for write tracking. Calls, field
reads, aliases of the flag and further flag consumers disqualify this
rewrite. The machine pass additionally requires register allocation.
It intersects the available literal or load at forward control-flow
joins and remaps branch targets, write sections and loop latches after
removing duplicates.

The first attempt to direct every named right operand to r3 disrupted
spill allocation. Six public cases took 1 to 3 more CU. Restricting this
change to input words and literals preserved the local allocation choices
in those cases. A global claim about speed would need more evidence.

## Reproduction

Run `python -B -m unittest discover -s tests -p test_scalar_comparisons.py`.
For the signed examples on inputs 5 and 2, with compact arithmetic and
register allocation enabled in both builds, the observed results are

| Program | Ranges off, bytes | Ranges on, bytes | CU off | CU on |
|---|---:|---:|---:|---:|
| Warehouse inventory | 880 | 640 | 65 | 47 |
| Meter with a strict upper threshold | 712 | 584 | 55 | 42 |

The checked financial corpus uses the same source and flags as PR #85.
Its ELF fell from 27,352 to 13,768 bytes. The 140,000-case replay reduced mean CU from 435.370 to 285.105 and median CU from 348 to 188. The checked controls also passed the rejection and rollback cases. Rust retained the advantage on rent transitions, compute budgets, leader priority and block admission. Consult the full
[per-push paired report](matrix/EQUIVALENCE.md) for the distribution
over 140,000 successful cases. These figures cover arithmetic operations,
not complete financial programs.
