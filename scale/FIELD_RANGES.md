# Reusing account bounds in checked arithmetic

The following code should report 6203 for an excessive request. After that
comparison succeeds, subtracting the same quantity from the unchanged field
cannot underflow. Writing a different, disjoint field does not change this.

```text
require qty <= state.source else 6203
state.sent = qty
state.source = state.source - qty
```

## What a reviewer needs to check

- **OnlyIf**. The pass may remove a compiler arithmetic check only when
  the operands' bounds or a dominating comparison imply that the operation
  is defined. The existing typed analysis alone treats field reads as
  unknown. A declared destination type does not constrain the bytes read.
- **Works**. Given sufficient compute, both versions should accept the same
  inputs. If a premise is missing, keep the original arithmetic check.
- **Effect**. Preserve account reads, source guards, the first error code,
  resulting bytes and rollback. The implementation has no new permission to
  skip a memory check or reuse a value loaded from an account. CU can differ.
  Outcomes with a budget between the two costs can also differ.

`field_ranges=True` is an experimental Python compiler and bundle option.
It requires `typed_ranges=True` and runs in optimized checked integer code.
Defaults and the source language are unchanged.

[FieldRanges](../rb/field_ranges.py) starts from physical u8 or u64 loads
on fixed, owned, non-aliased accounts outside groups. It recognizes a
successful scalar comparison with a literal or immutable word, including
the existing unsigned order lowering. The non-strict relation suffices
for subtraction. For example, if `a >= b` then `0 <= a - b <= max(a) - min(b)`.
The proof on a branch applies only along its true edge. At a join the
compiler combines bounds from both reachable arms, retaining only shared
inequalities and outer immutable bindings. An omitted else contributes
the incoming facts. No assumption is made about which arm will execute.

Before a scalar store, only comparisons for byte-disjoint fields of that
same account can survive. Loop boundaries, external calls and
unknown effects discard account comparisons. A successful immutable let
can retain a bound on the captured value across a store. Its bound is
separate from the current field, expires at scope boundaries and is
consulted only during arithmetic analysis. A pure native u64 call can use
its caller's scalar bounds. A shared body must cover every emitted call
site, including unknown operands. The result interval on success alone
cannot justify removing a call's error check. Callee parameters have their
own scope. See [field flow regressions](../tests/test_field_flow.py).

We tried feeding captured bounds into the general typed facts. That could
also change explicit guard removal and expression reuse. The narrower
version gives up some savings to keep these decisions separate. A prototype
also produced an empty interval from contradictory guards. The shared
intersection routine falls back to the prior interval and keeps unreachable
division compilable. [Tests](../tests/test_field_arithmetic.py) exercise both
error paths, mutations, callbacks, branch scope, backedges and late rollback.

## Initial measurements at 1cab0fa

Run `python -B -m scale.matrix.predicates --profiles --out ../report` with
the pinned VM dependencies. The field comparison uses one typed IR per
local fixture and fixes the scalar profile with private spills enabled.
See `field-ranges.json` for individual cases and hashes.

| Local fixtures | Disabled | Enabled | Lower | Higher |
| --- | ---: | ---: | ---: | ---: |
| Sum of 49 ELF sizes in bytes | 147,984 | 146,216 | 18 | 0 |
| 151 successful transactions in CU | 270,114 | 269,604 | 46 | 0 |
| 127 rejected transactions in CU | 79,848 | 79,613 | 23 | 0 |

The remaining 31 images have identical hashes. Examples include the
staking epoch fixture (2,536 to 2,504 bytes), the lending fixture (14,384
to 13,960) and portfolio stress (35,456 to 35,192). These are separate
local fixtures. Their aggregate size cannot predict deployment cost.

For workload 50 the [matrix workflow](../.github/workflows/program-matrix.yml)
first rebuilds the [pinned control](https://github.com/SrMessiSOL/percolator-rootbit/tree/f751be7944f89d2f388af8ffc865ff0a96c91820/lean_core).
With `ROOTBIT_HOME` pointing at this checkout, run
`python -I rootbit/scale/matrix/field_core.py core report` in that workflow
layout, with the original `report/core.elf` and a fresh CSV destination.
The new image retains the linked check inventory. It shrinks from 277,528
to 277,416 bytes. The 84-transaction history across 23 selectors uses
181,295 CU versus 181,463. Of these 84, 62 cost less and 22 tie. All
927 matcher cases tie, including 17 historical VM-only transactions above
the wire limit. Suites can overlap. The harness gates individual size
and CU regressions and writes `field-core.csv`.

This is bounded execution evidence and a linked memory inventory.
General proof of compiler equivalence, full protocol coverage, arbitrary
CPI environments and improvements for every program remain open.

## After branch joins and native calls

With the same option enabled, the 49 images total 146,088 bytes.
Successful cases use 269,596 CU, rejections 79,609 CU. That saves an
additional 128 bytes and 12 CU against 1cab0fa. The 23-selector image
is 277,408 bytes. Its history uses 181,293 CU. Matcher costs still tie.
These incremental gains are small. The field report compares against
the disabled option and includes the earlier improvement.

## Ordering across pure functions

An unsigned subtraction can omit its underflow branch only when the
operands are ordered at the subtraction. The caller still evaluates the
original guards and arguments. Rename comparisons between immutable
operands or a fixed field and an immutable operand to the corresponding
parameter names. A shared body intersects these comparisons across all
incoming sites. A site may use stronger local evidence only for its own
return check. One unknown caller, a reversed comparison or an intervening
overlapping store invalidates the corresponding assumption.

[Two signed programs](../tests/test_native_orders.py) exercise a nested
permutation and a join. The positive paths shrink from 1,064 to 992 bytes
and 824 to 776 bytes, respectively. The tests check boundaries, error
priority, intervening mutations, rollback and mixed callers in both orders.
[Wide native calls](WIDE_FLOW.md) use a separate two-limb condition.

Against `1ad011a` the incremental change is confined to Timelock in the
49-program matrix. It saves 32 bytes, two successful CU and four rejected
CU in total. With field ranges on, totals are 146,056 bytes, 269,594 CU
for success and 79,605 for rejection. Against field ranges off, 19 images
are smaller and 72 of 278 cases cost less. None cost more. The linked
23-selector workload is unchanged from `1ad011a`. Evidence for the
isolated examples does not predict the size of a larger program.

## Keep the reference when code generation changes

Rejecting a zero rent rate before account creation initially added one
instruction and one CU to the exchange step (7,077 to 7,078). The frozen
image digest and the per-case CU check both caught the change. The guard
stays. Outside the account header key cache, constant key words between
zero and `2^31 - 1` can use the immediate operand of the comparison.
Larger words still use a register. The number and order of comparisons
stay the same. [Certificate tests](../tests/test_owner_status.py) change
one word at a time, including both sides of the signed immediate boundary,
and check the original error and rollback.

The [workflow](../.github/workflows/program-matrix.yml) rebuilds both
historical control hashes using `1ad011a`. The next process verifies that
it imports the current compiler and checks two additional pinned images.

| Compiler on the same 23 selectors | ELF bytes | Exchange CU | 84 steps CU | 106 InitDex cases CU |
| --- | ---: | ---: | ---: | ---: |
| Frozen, field ranges off | 277,528 | 7,077 | 181,463 | 244,553 |
| Current, field ranges off | 277,520 | 7,076 | 181,462 | 244,537 |
| 4691ebb, field ranges on | 277,400 | 7,076 | 181,292 | 244,537 |
| 45a12ea, field ranges on | 277,160 | 7,076 | 181,166 | 244,537 |
| 015987d, field ranges on | 273,392 | 7,076 | 174,141 | 244,537 |
| Current, field ranges on | 273,144 | 7,076 | 174,141 | 244,537 |

Against `4691ebb`, the [bounded high product](WIDE_FINANCE.md) saves 240
bytes and 126 CU in three of the 84 steps. Three of 927 matcher cases
save 54 CU combined, the rest tie. The comparison gates each transaction
against the current disabled build. Initializations overlap with the
continuous path, so the costs cannot be added together.
The Lean reference for these tests is 265,912 bytes. The Rootbit image
is still larger, and equivalence outside these subsets is unproved.

On the 49 local fixtures only price observation and governance changed
from `4691ebb`. With field ranges on the totals are 145,672 bytes, 269,450
successful CU and 79,573 rejected CU. Compared with field ranges off,
20 images shrink, 52 successes and 25 rejections cost less and no case
costs more. This profile differs from the isolated multiplication tests.

## Division at 015987d

[Bounded division](BOUNDED_DIVISION.md) removes four temporary slots for
eligible unsigned magnitudes. Against the previous field-enabled build,
the 23-selector image saves 3,768 bytes. Of 84 continuous steps, 59 save
7,025 CU combined. Of 927 matcher cases, 872 save 1,796,936 CU combined.
All other cases tie. The matcher includes 17 VM-only cases. The reference
still takes 7,480 fewer bytes than Rootbit for this subset.

With the full field profile, 21 of 49 images shrink relative to field
ranges off. The totals are 145,416 bytes, 269,009 successful CU and
79,368 rejected CU. There are 55 cheaper successes, 25 cheaper rejections
and 198 ties. Measure the division decision alone with
`PYTHONPATH=tests python -B -m test_bounded_division`.

The wider divisor path saves another 248 bytes on the same Core build.
It does not lower aggregate compute on the continuous history or InitDex.
The image still exceeds the pinned Lean subset by 7,232 bytes.
