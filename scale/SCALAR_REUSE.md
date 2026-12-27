# Reusing scalar inputs in checked handlers

## Expected behavior

A developer should be able to write `require width <= 4096` followed by
`out.area = width * height`. The check and the calculation should use the
same value when the compiler can establish that the original read still
holds. Another example is a fixed sensor calibration checked before its use
in a sum. Neither example needs a source annotation.

The checked backend already reuses adjacent predicates and short private
spills. Its single predicate fact expires when another input is checked.
The generated code can reload a sequence of already validated inputs.

Try retaining repeated reads in otherwise unused registers in straight-line
code. Require an unchanged address, width and contents and a proven dead
register over the entire interval. Preserve every first read, check, error
and account write in order. Stop at alternate entries, nonterminal side
exits, calls, unknown effects and protected writes. Leave uncertain cases,
outlined code and unchecked profiles alone. Reject rewrites that introduce
instructions on any path. Measure ELF size and CU separately. Test both
examples, rejected inputs and cases that lose a premise.

## What changed

The first attempt restricted reuse to straight-line code. It removed 14
slots in the arithmetic image, but left the repeated reads after short
conditionals in place. The retained implementation also handles forward
edges when the first read dominates every use. It rejects jumps past that
read into the interval, backedges, calls and protected sections. Each
renamed lifetime ends before another entry. A taken branch must leave the
original register dead on its target. The last use may update the value
in place once every earlier lifetime has ended.

The compiler checks the load width, base and displacement. It forgets a
fact after changing the base or writing memory. A direct stack store can
preserve only a fact about a proven input address. The spare register must
be dead at entry and unused for the entire interval, including by other
rewrites. Search is limited to windows of 128 instructions and individual
lifetimes spanning at most 64 instructions after the load. These are
compile-time limits. An unproved case leaves the instructions in place.
No runtime guard is removed. Outlining retains the existing code selection.

## Evidence

Run `python -B -m unittest discover -s tests -p test_scalar_reuse.py`.
The signed LiteSVM cases compare the same checked profile with and without
the new pass. They cover both successful outputs, the first failing guard
when two fail and rollback on rejection after a write.

| Input | Previous bytes | New bytes | Previous CU | New CU |
|---|---:|---:|---:|---:|
| Sheet, 4096 by 2048 | 600 | 584 | 42 | 40 |
| Calibration, gain 7, offset 19, reading 213 | 672 | 656 | 47 | 45 |

The [arithmetic replay](matrix/EQUIVALENCE.md) used all 140,000 successful
vectors, 10,000 in each family. The checked image with compact math,
register allocation and typed ranges fell from 12,736 to 12,472 bytes.
Mean CU fell from 275.708 to 273.670, median from 156 to 155.5, p95 from
545 to 543 and maximum from 3,504 to 3,503. The direct comparison against
the same compiler with `rb.registers.retain_reads` disabled recorded
84,222 cheaper cases, 55,778 ties and zero increases. Both checked profiles
in the standard replay also reproduced the five rejection codes and rollback.

| Mean CU | PR #87 | With reuse | Rust archive | Crust archive |
|---|---:|---:|---:|---:|
| Rent transition | 97.139 | 91.139 | 93.033 | 60.628 |
| Compute budget | 113.064 | 111.558 | 104.881 | 66.420 |
| Leader priority | 146.000 | 139.000 | 125.000 | 88.000 |
| Block admission | 92.816 | 86.816 | 89.915 | 54.408 |

Against archived Rust, 120,000 cases used fewer CU and 20,000 used more.
The two remaining families are compute budget and leader priority. Crust
used fewer CU in all 140,000 cases and its archived ELF was 10,184 bytes.
The fee schedule and the two swap families account for 55.7% of the total
CU gap with Crust on these equal-sized samples. The input and output fee
swaps did not improve. The next comparison should isolate checked wide
division and call overhead in those paths before changing the algorithm.
The archived costs establish where the difference occurs. They do not
establish the cause, rejection equivalence or deployment cost.

| Checked image | SHA-256 |
|---|---|
| Previous | `04f6c7d59c2d092fc760c159d24e089f6984f20da4f06f9a920208d01b278609` |
| With reuse | `55d778b100c4334385615482f5a06c865b53ba765a2017b15dc058005b9f973b` |
