# Checked 128-bit products with one bounded factor

A percentage or price tolerance may fit 32 bits even when the amount
uses all 64 bits. Their product can require 96 bits. The compiler still
computes both words and retains every error check.

## Guarantees

- **OnlyIf**. The [emitter](../rb/checked_wide.py) uses this path when
  `field_ranges` and typed ranges are enabled and the current bounds
  prove one factor is in `[0, 2**32)`. It keeps both operand loads in
  source order. An unknown range keeps the full multiplication.
- **Works**. Let `B = 2**32`, `x = a*B + b` and `0 <= y < B`. The low
  word is the original product modulo `B²`. The high word is
  `floor((a*y + floor(b*y/B))/B)`. Dropping the inner fraction leaves
  the outer floor unchanged. The inner sum is at most
  `(B-1)² + B-2 < B²`, so no carry or overflow is lost. With `wide_ratio`
  the short exit returns zero when `a*y == 0`.
- **Effect**. The new arithmetic uses only scratch registers r2 to r5.
  It needs no private stack slots. Subsequent rounding, destination
  writes and transaction rollback stay under the usual checked rules.

## Reproduction

Install the repository's pinned LiteSVM environment. From the repository
root run the [tests](../tests/test_wide_finance.py) and the optional
full local matrix comparison.

```sh
python -B -m unittest discover -s tests -p test_wide_finance.py
PYTHONPATH=tests python -B -m test_wide_finance
```

The control disables only `bounded_high_product`. Both builds enable
typed and field ranges, word proofs, compact arithmetic, private spill
reuse and register allocation. The signed replay compares exact receipts,
fees and state with the other build and the program's independent oracle.
The focused fee fixture also covers both operand orders, a carry over
`2**64`, the largest admissible operands, a failed guard and a failed
post-write condition. Replacing a previously bounded rate with an
arbitrary u64 must use the full calculation.

| Local program and signed case | wide_ratio | ELF bytes before / after | CU before / after |
| --- | --- | ---: | ---: |
| Price window, wide product | off | 1,936 / 1,680 | 186 / 154 |
| Governance, entire supply | off | 2,784 / 2,656 | 248 / 232 |
| Price window, wide product | on | 1,904 / 1,696 | 165 / 153 |
| Governance, entire supply | on | 2,768 / 2,664 | 245 / 233 |

Of 49 local programs, two changed in each profile. Of the same 278
signed cases, eight consumed fewer CU with `wide_ratio` off and two
with it on. No case used more CU. The remaining 47 programs include
the Token-2022 fee model, whose changing rate lacks a usable immutable
bound. These are model comparisons with sufficient compute. They do not
cover other programs, all inputs or behavior under compute exhaustion.
