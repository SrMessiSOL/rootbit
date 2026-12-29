# Use a checked divisor range after a native return

## Observable contract

A freight manifest splits a wide quantity into full packs and a residue.
Its size comes from a native pricing function. The function must still
run, including its possible failures. A successful return can establish
that the size fits the two-digit division routine.

```text
native fn width(n:u64) -> u64 = n % 4294967296 + 1
let size:u64 = width(tier)
manifest.packs = cargo / u128(size)
manifest.spare = cargo % u128(size)
```

A separate meter uses an input constrained by a guard and divides only
on active iterations. A zero period is legal for empty work. If the loop
executes a division by zero, report the original arithmetic error and
roll back earlier writes. Preserve prior guard failures and any untouched
bytes. No check may move out of its original control-flow path.

## Why a different lowering is valid

The existing literal path uses base B = 2^32. A materialized immutable
word in [1, B] admits the same lowering. Each partial remainder R is
less than the divisor D, hence R * B + digit <= D * B - 1 <= 2^64 - 1.
If the range includes zero, keep the runtime zero check before the
first remainder. The checked source guard and caller evaluation are
unchanged. Trust only the current path's range for a named word and a
zero upper limb. Ignore mutable words and live account fields. Fall back
for unbounded divisors, nested expressions and unavailable caller facts.
Keep the optimization behind `word_proofs`.

## Evidence and limitations

Run `python -B -m unittest discover -s tests -p test_native_words.py`
with the pinned LiteSVM dependencies. The compact profile uses checked
integers, typed ranges, compact arithmetic and register allocation. Each
pair changes only `word_proofs`. Ordinary division is also tested. A
bounded divisor makes the existing direct emitter eligible in the compact
profile, including its existing immutable quotient reuse for a paired
remainder.

| Program | Compact control bytes | Candidate bytes | Example control CU | Candidate CU |
| --- | ---: | ---: | ---: | ---: |
| Freight, maximum cargo, tier 6 | 1,904 | 968 | 161 | 89 |
| Meter, 4 slots, 4 active | 1,424 | 1,040 | 343 | 231 |
| Meter, 1,000 slots, 4 active | 1,424 | 1,040 | 7,315 | 7,203 |
| Meter, 1,000 slots, 1,000 active | 1,424 | 1,040 | 75,043 | 47,043 |
| Meter, 1,000 slots, active with zero period | 1,424 | 1,040 | 49 | 49 |

The meter repeats a division of the maximum u128 by seven, writing the
last active index and quotient to the same account. Changing capacity
alone preserves the ELF size. Checked division saves 28 CU per active
iteration here. Empty slots still require a scan. These are arithmetic
and control-flow probes, with no per-slot account lookup. The loop bound
of 65,535 compiles. At 65,536 the existing semantic check rejects it.
Execution was sampled only up to 1,000 slots. The tests compare whole
transaction receipts with sufficient compute, including arithmetic
failure inside the native function and after the first state write.
