# Bounds at the point of selection

An order picker and an inspection program read fields of a selected
record. A failed search must report its original error, even when later
reads or writes would also fail. A selected index can be unrelated to
the loop counter. A second case unpacks an index from a saved work list.
Changing that list must not change the previous immutable remainder.

Use existing expressions such as `require found < 8 else 71` followed by
`load64(book, 16 + found * 24)` and `let slot:u64 = work % 8`. Earlier
versions recognized only an induction variable with a fixed bound. Keep
the guard that establishes the range. Reuse the fact only on its success
path with the exact same frame word. Verify the actual branch or remainder
operation, frame preservation, extent, stride and final linked load.
Keep the ordinary check on an unproved source, a write to the index, an
unrelated guard, a scope change or an insufficient account extent.

For an index used solely in safe record address expressions, retire the
dead arithmetic as well. A checked intermediate can fail even when its
final result is small. Each removed intermediate must be independently
bounded. Preserve all other uses, including later dynamic stores.

Vary the physical record count and the number of accounts separately.
Measure final state, rejection, rollback, bytes and execution cost for
each case. Reject shortcuts that only help a special field or program.

## Scope

The checked dispatcher with typed ranges and record bounds accepts a
strict unsigned upper bound on a local mutable index or the immutable
remainder of such a word by a positive constant. A branch, redefinition,
unknown call or scratch-slot reuse prevents carrying the witness. The
checker matches the relevant frame word and actual rejection or modulo
instruction. A retained base can cross private word copies only. No
reused base may have an alternate entry. This does not prove arbitrary
indexed stores or a relationship between two independently selected
indices.

The first build reloaded the selected word at a guard immediately after
storing it. A one-job rejection increased from 116 to 117 CU. Where r2
still holds the stored word and no branch can bypass the store, the
checker now recognizes the original predicate directly. That rejection
is back to 116 CU. Compact immediate remainders have their own checked
instruction form. A narrowed wide operation and a native call between
selection and use retain their original load checks.

## Scaling experiment

Run `python -B -m scale.collections.selection` for the full signed report.
CI saves it as `selection.json`. Both profiles use the same checked
source, register allocation and typed ranges. Only the dispatcher record
option changes, including previously supported induction proofs. These
figures do not isolate a single pass or compare two compiler revisions.

Two independent programs vary record capacity (2, 4, 8, 16, 32, 64) and
the number of additional writable accounts (1, 4, 8). Each of the 36
configurations runs six consecutive signed transactions against a live
local bank for each build. Verify every account, fee, first error,
instruction index and absence of unexpected effects. Exercise the last
record, two calls per transaction, rollback on the second call and a
later successful update.

| First call | Records | Jobs | Control CU | Optimized CU |
|---|---:|---:|---:|---:|
| Courier | 2 | 1 | 175 | 155 |
| Courier | 64 | 1 | 175 | 155 |
| Courier | 64 | 8 | 917 | 757 |
| Calibration | 2 | 1 | 237 | 194 |
| Calibration | 8 | 8 | 1,169 | 914 |
| Calibration | 64 | 8 | 2,681 | 1,754 |

The courier ELF fell from 1,656 to 1,480 bytes and calibration from
1,936 to 1,672 bytes. Neither grew across these capacities. The direct
lookup is flat at fixed job count. Reconciliation still visits every row,
adding 15 CU per row in the optimized program versus 27 in the control.
Across 216 transactions 210 cost less and six tied. Total CU fell from
224,958 to 166,614. Limits, full protocol scalability, deployment costs
and other data distributions require separate measurements.
