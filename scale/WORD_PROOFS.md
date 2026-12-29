# Narrowing in checked products

The source pattern is a rounded value reused at several scales.

```text
let units:u128 = (u128(amount) * u128(price) + 999999) / 1000000
require units <= 18446744073709551615 else 34
let charge:u128 = units * u128(rate)
```

In the unsigned word IR, `(hi, lo) <= (0, MAX)` holds exactly when
`hi == 0`. Keep this test and its original error at the same logical
point. A failure must precede subsequent multiplication or storage.
Use the result only for immutable snapshots. A zero high word cancels
a cross term in a subsequent product. The low words still need the
full 64 by 64 product, including its upper limb. Rounding and the
carry into that limb remain checked.

The optional `word_proofs` policy requires typed ranges. Recognize only a
complete private unsigned comparison of adjacent let bindings. Restore
incoming facts at every branch boundary and loop exit. A zero-iteration
loop, an alternative branch, a different bound, an observable order
flag, or a mutable operand cannot establish the fact. Preserve the
indices and protected lines of the original write trace. A literal
positive one-word divisor also establishes nonzero at emission.

Acceptance requires independent integer results for full-width products,
exact errors and unchanged opaque state, including after failed
transactions. Measure separately at fixed capacity and varying activity.
Leave existing build profiles unchanged unless explicitly selected.

## Measured scope

The 49 single-account programs hold compact math and registers fixed.
Only the swap model changes with ranges already enabled. It saves 200
bytes and 13 CU on four inputs. The dedicated carton and metering
programs shrink from 2,552 to 1,712 and 1,800 to 984 bytes, respectively.
On the pinned Lean Core subset the optional policy takes 157,208 bytes
to 150,600 and saves 44,885 CU on 315 of the 830 matched histories.
101 still use more CU than Lean. The two images expose different ABIs.

The [Lean governance write model](https://github.com/SrMessiSOL/percolator-meta-lean/blob/main/dispatch/Percolator/DecisionEffects.lean)
separates the write footprint from the transition rule. The independent
[byte oracle](matrix/frames.py) applies that idea to signed VM tests.
Each fixture names permitted fields at external ABI offsets. It computes
their values independently, retaining every other byte. Reject overlapping
or out-of-range fields. Cartons, the meter and classic BurnChecked share
the oracle. Tests compare the whole record, including nonzero unrelated
bytes, and require the original state on rejection. This is sampled
evidence. No Lean theorem transfers to the Rootbit compiler.
