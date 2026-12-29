# Register reuse in the checked ratio helper

OnlyIf. Run this experiment solely with optimized checked-word ratios,
`compact_ratios=True` and `bounded_ratios=True`. The latter also requires
`path_bounds=True`. The register choice is internal to the shared helper.
It does not depend on the application, selector, argument value or a
source-level assumption about the denominator.

Works. Division by zero, adjustment underflow and quotient overflow keep
their original rejection points. Moving the high-word overflow check to
the wide path was discarded because an overflowing result would then
execute an extra conditional jump. After those checks the high word is
strictly below the nonzero divisor. When the high word is zero, one
64-bit division is sufficient. This path now clears the status and exits
locally, saving one taken jump at a cost of one extra instruction slot.

Effect. Once rounding has finished, r5 no longer carries live input.
A zero-extending MOV32 keeps the low digit there while r0 becomes the high
digit. Small divisors use r0 for the upper quotient. In the normalized
case the first estimate consumes the high digit before the second estimate
can reuse r0. Both correction rounds are unchanged. There is no copy of the
final quotient back into r0. Every success exit sets r5 to zero, and every
arithmetic failure still returns through the shared error exit.

## Independent controls

Run `python -B -m unittest tests.test_split_ratio` with the pinned VM.
The control disables only the new register assignment and early return.
Both sides use the same compiler options, source bytes, signed input
and starting account state. The external programs are pre-existing
Rootbit models of the specific operations below, not full protocol ports.

| Model | ELF bytes before | ELF bytes after | CU saved | Lower / tied / higher |
|---|---:|---:|---:|---:|
| Linear vesting | 2,416 | 2,400 | 4 | 3 / 3 / 0 |
| SPL Stake Pool deposit | 3,984 | 3,968 | 8 | 6 / 2 / 0 |
| SPL Token Swap | 9,880 | 9,864 | 10 | 5 / 4 / 0 |

The same changes in size and CU were observed with `wide_ratio=True`.
Each profile is a separate replay of the same 23 input cases. The other
46 local models produced identical images. The swap model also contains
a full-width division outside this helper. Its savings are in the fee
calculation and do not establish an improvement for arbitrary u128 divisors.

The edge replay checks 342 cases across floor, ceiling and strict rounding
against Python integer arithmetic. It compares signed receipts, fees,
state, exact arithmetic errors and late rollback. With adequate compute,
254 became cheaper and 88 tied. The existing legacy-selector ELF proof
does not establish this checked variant, equivalence at compute exhaustion
or arbitrary caller behavior. Keep the experiment opt-in.
