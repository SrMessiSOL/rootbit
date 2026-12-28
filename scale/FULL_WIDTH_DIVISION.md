# Compact division with a two-word divisor

OnlyIf. Preserve permission checks, operand order, a zero-divisor error,
and the signed minimum divided by minus one error. A guard before the
division still wins. A guard after it can still roll back the transaction.

Works. For a nonzero unsigned divisor D and a u128 dividend N, with a
valid VM and sufficient compute, return the quotient and remainder
determined by N = QD + R, 0 <= R < D. Keep signed rounding in the checked
wrappers. Source expressions stay `n / d` and `n % d`.

Effect. Change only the implementation of the arithmetic. The meter test
writes a stamp before the division, stores both 128-bit results, and
checks the complete resulting account or its restoration on rejection.

## Emission and proof obligations

Enable `wide_ratio`, `compact_math` and `compact_ratios` with typed ranges.
This optional combination previously used generic frame saves and up to
64 restoring steps on every full divisor with a nonzero quotient. It now
stages all four limbs once, in source order, using the existing checked
top-level binding restrictions. Unknown scratch-register liveness and
proven one-word divisors retain their existing paths. The original guard
still rejects a zero divisor.

Write N = H·2^64 + L and D = U·2^64 + V. With U > 0 the quotient fits in
a word. When N >= D and floor(H/2) < U, N < 2D. Hence Q = 1 and R = N-D,
including the borrow from L < V. This condition is sufficient. Other
quotients of one can take the ordinary path.

Otherwise begin with prefix H and 64 remaining bits in L. Inspect the high
word of the next prefix after appending one byte. A high word below U
proves this prefix is below D. Drop those eight leading zero quotient
bits. If that comparison fails, undo only the trial high word and resume
restoring division with the prior prefix. At loop entry at most 112 bits
have been consumed, so the trial shift cannot overflow. At most seven
bytes are skipped. At least eight bits remain for the original divider.

When U = 0, the remainder fits one word. Use the existing two base-2^32
digits in a shared loop. The test for a remainder below 2^32 happens
before each digit. A larger remainder resumes the bit loop with 64 or
32 bits outstanding. An early trial ran the prefix scan on narrow inputs
and regressed one high-amount fee case by one CU. Routing U = 0 directly
to the digit loop removed that cost.

## Reproduction and limits

Run `PYTHONPATH=tests python -B -m unittest test_full_width_division`.
The control disables only this new lowering, with the other profile
choices identical. LiteSVM compares the same signed messages, errors,
account bytes, fees and rollback against the control and Python integers.
The meter ELF shrank from 2,824 to 2,632 bytes. Its 341 cases include
223 full-width divisors. Those 223 fell from 462,829 to 320,044 CU in
aggregate and all improved. Among the remaining cases 109 improved and
nine tied. A separate signed-magnitude wrapper covers 40 input pairs.
The linked test checks the final binary's dynamic write inventory.
It does not prove the divider equivalent for every input.

| Meter dividend and divisor | Control CU | Candidate CU |
|---|---:|---:|
| Maximum u128, maximum u128 | 2,107 | 139 |
| Maximum u128, 2^110 | 2,356 | 1,321 |
| Maximum u128, 2^64 | 3,238 | 3,223 |
| Maximum u128, zero | 43 | 43 |

Three pre-existing matrix models changed. These measurements include
narrow operands on the same generated dynamic path and do not imply
that every fixture exercises a nonzero upper divisor. These are selected
application models. The original Rust and Lean implementations are
outside this isolated comparison.

| Model | Control bytes | Candidate bytes | Total CU saved | Lower / tied / higher |
|---|---:|---:|---:|---:|
| Meteora DLMM fees | 7,352 | 7,344 | 41 | 4 / 3 / 0 |
| SPL Token Swap | 9,824 | 9,488 | 520 | 8 / 1 / 0 |
| Orca Whirlpools | 4,976 | 4,776 | 3,641 | 7 / 2 / 0 |

Long quotients still require up to 64 restoring steps. The aggregate
depends on the input distribution. This evidence covers neither compute
exhaustion nor all calling contexts. The default remains unchanged.
