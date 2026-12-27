# Checked wide arithmetic

## Expected behavior

Keep the existing spelling `u64(u128(x) * u128(y) / u128(d))`. It must
evaluate operands in source order, multiply exactly in 128 bits, round
down and reject zero divisors or a quotient outside the u64 domain.
A nonzero high word in the product alone is not an error. For the
round-up variant, check the divisor before computing the adjustment.
Subtracting one from a zero product must still fail in the strict variant.
Every arithmetic failure returns the original code and preserves rollback.

A product narrowed immediately to one word must reject overflow. If
both limbs of an expression have been proved redundant, only the
necessary word operations should remain. Keep unknown and observable
intermediates, aliases, dynamic write boundaries and the native ABI.
Limit specialization to opt-in typed ranges. Share expensive routines
where useful, but inline inexpensive expressions if their intermediate
ranges justify it. Retain the general path if any premise is missing.

Check unit conversions and independent financial calculations with
signed transactions and a host integer oracle. Include full-width
dividends, rounding at the largest accepted value, overflow, zero,
observable intermediate results, source-order failures and rollback.
Measure ELF size and per-case CU with unchanged fixtures. Check
external comparison provenance and distinguish replay from archives.

## What the compiler can prove

The existing lowering expands multiplication into five base-2^32
bindings. The range pass checks the complete expression trees, limb
order, adjustment, guards, error codes and lifetimes. A changed
coefficient, intermediate use or shadowed intrinsic prevents that
fusion. Each surviving result keeps its original binding. Removed
statements leave holes in the compiler's private list so write tracing
and diagnostics can still use the original indices. The public binary
IR and syntax are unchanged.

* Two words multiplied together always fit in two words. When both
  limbs are observed, compute the low word with wrapping multiplication
  and the high word with the exact cross-product carries. When ranges
  prove the product fits one word, the high projection is zero. An
  immediate cast to u64 instead requires checked word multiplication.
* For a dividend H × 2^64 + L and word divisor D, the quotient fits a
  word exactly when H < D. That condition excludes zero. Keep the
  quotient calculation after the guard. A word divided by a word can
  use scalar instructions, including their original zero check.
* For a narrowed product divided by a word, reuse the existing shared
  ratio routine. It retains exact floor, round-up and strict rounding
  obligations. A zero product must fail before strict decrement. The
  largest product plus D minus one still fits 128 bits. Select scalar
  code only when the adjusted intermediate fits, or keep a required
  checked decrement. A named product can fuse only if both copied limbs
  have no independent use.
* The [native call analysis](WIDE_NATIVE_FACTS.md) uses a separate
  parameter environment for each frame. Scalar inlining now estimates
  loads, immediate widths, spill/reload instructions, argument staging
  and reusable bodies. This is a local estimate of emitted slots and
  executed instructions. It has no profile of path frequency.

## Review and results

An early implementation disabled the register pass on every handler
containing a shared ratio. A branch bypassing the call cost six extra
CU. Checked ratio sites now act as full register and memory barriers
during allocation, so independent straight-line regions retain their
optimizations. The linker resolves symbolic ratio sites separately
from native sites. An initial filter broke the 3.4 calibration and was
replaced with a native-only exclusion. Tests also exercise shared
handler relocation, partial patterns and invalid identifiers.

The first full dispatch replay then exposed 219 increased public CU
counts, up to 39 CU, despite a smaller binary and lower total CU. One
unchanged handler gained a new 48-slot shared region. Its stub and
shared return added 13 instructions on a successful path. The size-only
decision had missed that cost. With typed ranges enabled, cap estimated
extra work at one slot per four original slots, including the shared
stores and return. Keep an over-budget region inline and reserve its
interval so overlapping candidates cannot replace it later. This
heuristic measures straight-line overhead. It cannot predict path
frequency, branches or loop counts. Pull requests therefore also check
every matched public case against the previous snapshot.

The fixed [financial workload](matrix/EQUIVALENCE.md) ran the same
checked source with typed ranges enabled before and after this change.
The control is PR #84, commit `422bfcd`.

| Metric | Previous | Candidate |
|---|---:|---:|
| ELF bytes | 55,384 | 27,352 |
| Mean CU | 1,151.865 | 435.370 |
| p95 CU | 4,040 | 695 |
| Maximum CU | 24,912 | 4,069 |

Of 140,000 successful inputs, 80,000 consumed fewer CU and 60,000 tied.
These data describe the 14 operations. They do not establish complete
protocol equivalence or a language ranking. See the [peer build
recipe](matrix/PEERS.md) and the per-push reports for implementation,
version, digest and replay scope. The checked program is still larger
than several peers, and legacy numeric helpers still cost less here.
The next useful experiment is to profile the remaining checked conversions
and wide operations separately on unrelated inputs.
