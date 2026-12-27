# Full-width quotient and remainder

## Expected behavior

An equipment meter apportions accumulated unsigned 128-bit readings to an
arbitrary u128 scale. A packing program rounds an unsigned count up to a
u64 batch size. Both use the ordinary checked operators. Preserve both
limbs of a stored quotient, the exact remainder, the first error and every
account byte on rejection. Include a late failure, a zero divisor, a zero
low divisor limb with a nonzero upper limb, all-ones inputs, arithmetic
overflow in a round-up and strict decrement from zero. Keep the checked
signed wrappers and narrowing guards.

The word-ratio optimization only helps a narrowed quotient matching one of
its templates. The general divider still stages four operands on the stack
and can process 64 single-bit steps. Limit the change to checked,
entry bindings using typed ranges with the separate compact math profile
disabled. Retain all checks when
proofs do not apply. Compare signed transactions to the previous generated
code and an independent unbounded integer oracle. Measure the emitted
images and instruction costs separately.

## Lowering and assumptions

Only ordinary leaf loads in a top-level checked binding can target their
final registers immediately. The input pointer lives in r0. Scratch
registers r1 through r5 do not hold persistent account or local state
at this boundary. Protect any r6 through r9 used by the calculation.
Keep the existing path for nested expressions, user calls, pinned locals,
unproved shapes and the independent compact math policy.

For a two-word divisor D, let the dividend be N = H × 2^64 + L. When
floor(H/256) < D.high, floor(N/256) < D. The first 56 quotient bits
are zero. Start the remaining eight binary steps with that exact
remainder. Otherwise keep the conservative loop. A runtime zero upper
divisor limb still takes the original word path with its zero guard.
The upper remainder for a word divisor is always zero after the guard.

With a proved word divisor d, the upper quotient remains floor(H/d).
Start with R = H mod d. For each of the two digits v of L in base
B = 2^32 compute divmod(R × B + v, d), appending the quotient digit.
The new remainder again satisfies 0 ≤ R < d. If R < B this fits one
word. A small constant d ≤ B guarantees this on both steps.

Otherwise d > B. Scale only the current partial dividend and d by
A = floor((B²−1)/d). Since 1 ≤ A < B, v × A fits one word and
R × A + floor(v × A/B) < d × A < B². The scaled divisor is at least
B²/2 since either d ≥ B²/2 or the unused gap is smaller than d.
Write it as h × B + l and the scaled partial dividend as u × B + w.
The estimate q = floor(u/h) is at most B+1 because u < h × B + l
and h ≥ B/2. The provisional residual is
(u mod h) × B + w − q × l. Both terms fit a word. A negative
residual needs at most two additions of the scaled divisor, each
decrementing the quotient digit. A carry on the first addition already
establishes a nonnegative residual. Its final value is below the scaled
divisor, so modular subtraction recovers it exactly. Divide by A to
obtain the original remainder. The surrounding checked additions and
subtractions still determine floor, ceiling or strict rounding.

## Signed replay

Run `python -B -m unittest discover -s tests -p test_limb_division.py -v`.
The [paired cases](../tests/test_limb_division.py) disable only direct
division in the control. This also prevents the later
[quotient reuse](PAIRED_RATIOS.md) that depends on direct lowering.
Both images must agree with the independent
integer model and each other on the signed receipts. The optimized
image must respect its static instruction bound.

| Workload | Cases | Prior bytes | Current bytes | Prior total CU | Current total CU |
|---|---:|---:|---:|---:|---:|
| Meter with u128 scale | 81 | 2,824 | 1,920 | 126,581 | 43,698 |
| Press with u64 batch | 109 | 1,896 | 1,296 | 92,903 | 12,462 |

The meter used fewer CU on 78 cases and the press on 103. The rest tied.
Additional controls cover a prior error, a late rollback, signed endpoints
and rounding. The program computing ceiling and strict quotients with a
constant batch size of 10,000 shrank from 2,656 to 1,704 bytes.

An initial version normalized the entire dividend when d > B. For
2^127 divided by B+1 it increased a paired quotient and remainder
from 159 to 207 CU. The current version tests each partial dividend
independently before scaling. One fixture needs two
corrections on both digits. These samples and arithmetic arguments
do not certify all machine instructions or guarantee savings on
unmeasured workloads.
