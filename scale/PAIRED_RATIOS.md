# Reusing quotient words

## Expected behavior

A meter emits both whole units and a residual from a fixed input reading.
A packaging line computes the number of boxes rounded up and the number
filled strictly before the last item. Keep ordinary checked expressions
such as `n / d`, `n % d`, `(n + (d - 1)) / d` and `(n - 1) / d`.
Each successful result must include both 64-bit words. Preserve the
original order of zero, underflow, overflow and user errors, including a
later rejection after a provisional write. The enclosing transaction must
revert every earlier effect on failure.

The typed lowerer currently computes separate low quotients and remainders
even when a successful quotient is still available. Reuse a private,
immutable low quotient only under a dominating binding with unchanged
operands. Keep the original checks and the unrelated upper quotient
calculation. Decline uncertain matches, including mutable account fields,
private slot reuse, a different divisor and facts that do not survive a
control-flow join.

## Why the substitution holds

Write B = 2^64. On a successful unsigned quotient let Q = floor(N/D)
and q = Q mod B. The low word of the residual is exactly
(N.low - q * D.low) mod B. If D.high is zero then the residual fits a
word, even if Q does not. Otherwise Q equals q. Subtract the high half
of q * D.low, q * D.high and the borrow from the low product from N.high.
The existing two-word product code computes the high half. The only
wrapping operations are private limb projections of the exact result.

For the rounding pair, both adjusted dividends must first pass their
original checks. For positive N and D,
floor((N + (D - 1))/D) = floor((N - 1)/D) + 1. Match the full adjustment,
carry or borrow, divisor guard and low quotient in the physical IR. The
other low quotient differs by one modulo B, in either order. The upper
quotient is still computed on the current adjusted dividend. This keeps
the correct high word even across a low-word transition from B-1 to zero.

Reusing the cached low word requires a checked entry with typed ranges,
an immutable input or local and a dominating private stack binding. The
existing fact scopes discard results introduced on sibling branches or
inside earlier loops. Fields, mutable operands, compact math, nested
expressions and stack slot reuse keep their original lowering. A
remainder preceding its quotient also keeps both original divisions.
Two matching divisors alone do not justify reuse. A different adjustment
such as subtracting two can change the number of boxes. Only the complete
supported forms qualify.

## Signed measurements

Run `PYTHONPATH=tests python -B -m test_paired_ratios` with LiteSVM.
The control disables just the paired substitution. Both builds include
the prior [division improvements](LIMB_DIVISION.md).

| Program | Cases | Prior bytes | Bytes | Prior CU | CU | Lower CU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Meter with a two-word scale | 81 | 2,528 | 1,920 | 110,231 | 43,698 | 78 |
| Press with a one-word batch | 109 | 1,736 | 1,296 | 17,423 | 12,462 | 103 |
| Box count, ceiling first | 30 | 2,528 | 2,032 | 3,401 | 3,134 | 17 |
| Box count, strict first | 30 | 2,544 | 2,048 | 3,312 | 2,946 | 17 |

All other measured cases tied. The [tests](../tests/test_paired_ratios.py)
check successful account bytes against Python integers and observe the
original errors and rollback on rejection. The controls cover different
divisors, changed state, a missing branch witness, reversed operations
and the two rounding orders. These results apply only to the measured
forms and do not establish whole-program equivalence.
