# Bounded divisors in checked 128-bit arithmetic

The [compiler](../rb/division.py) can divide a two-word magnitude by a
bounded word without saving four registers. The choice is local to one
checked binding. It uses the existing compact arithmetic and field-range
options, with typed ranges enabled.

- **OnlyIf**. Require a top-level binding with available scratch registers,
  a literal zero upper divisor word and a current upper bound of at most
  `2**62`. A zero divisor still fails before the first division. An unknown
  or invalidated bound uses the prior lowering. The compiler preserves the
  existing path for small immutable names eligible for quotient reuse.
- **Works**. For dividend `H * 2**64 + L` and divisor `D > 0`, start
  with `R = H % D`. If `R` is zero, the low quotient and remainder come
  directly from `L`. Otherwise consume the digits of `L` from the top.
  For a digit `v` of width `k`, `T = R * 2**k + v` is at most
  `D * 2**k - 1`. The table keeps `T` within 64 bits. The quotient
  digit `T / D` fits in `k` bits and `T % D` restores the invariant.
  The low word deliberately discards consumed bits while appending
  quotient digits. The high quotient remains the ordinary `H / D`.
- **Effect**. Only the low quotient or remainder calculation changes.
  Source operands execute in order. Rounding, narrowing checks, error order,
  state writes and rollback keep the checked rules.

| Proved bound on D | Digit widths in processing order |
| --- | --- |
| Up to `2**32` | 32, 32 |
| Up to `2**42` | 22, 21, 21 |
| Up to `2**48` | 16, 16, 16, 16 |
| Up to `2**56` | Try 32, 32. Finish with 8-bit digits if necessary. |
| Up to `2**60` | Try 32, 32. Finish with 4-bit digits if necessary. |
| Up to `2**62` | Try 32, 32. Finish with 2-bit digits if necessary. |

For the last three rows the compiler emits two bounded loops. A 32-bit
digit is safe precisely when the current remainder is below `2**32`.
If that check fails before either digit, exactly 64 or 32 bits remain.
Multiply the remaining digit count by `32 / k` and process all remaining
bits in groups of `k`. The same remainder invariant holds across this
transition. The narrow loop takes at most 8, 16 or 32 iterations. Its
maximum backedge counts are 7, 15 and 31 respectively. Beyond the last
bound a one-bit loop would lose the advantage of processing several
bits together. Retain the prior implementation there.

The emitter uses division and multiplication by powers of two.
An earlier version used raw shift instructions that the register allocator
treated as barriers. That version increased the cost of seven rejections
in the same workload.

Backedges also invalidate pointer facts. On the wider path the first
prototype added two CU to three invoice rejections. When staging a
marked input load in another destination register, the emitter now
records the new instruction identity with the unchanged base, offset
and width. An unmarked load cannot acquire this fact. This preserves
the private spill optimization before the loop.

## Reproduction

The [test suite](../tests/test_bounded_division.py) uses a guarded
account field for quotient and remainder and a separate rounded invoice.
It exercises zero, exact limits, carry, random full-width dividends,
stale bounds, overflow, a late rejection and rollback. The control
disables only `bounded_division`.

The wider tests cover both entries into the narrow loop, two successful
32-bit digits, zero divisors, an invalidating write and a late rejection
after both outputs change. Each measured case must stay within the
compiler's static instruction bound for the account-field example.
The decimal invoice rounds up before converting to a single word.
Both examples compare account bytes and errors to integer arithmetic.

| Wider example, amount and divisor | ELF bytes before / after | CU before / after |
| --- | ---: | ---: |
| Yield, `2**128 - 1` and `2**56` | 2,112 / 1,568 | 2,061 / 265 |
| Yield, `2**128 - 1` and `2**60` | 2,112 / 1,568 | 2,061 / 433 |
| Yield, `2**128 - 1` and `2**62` | 2,112 / 1,584 | 2,061 / 833 |
| Invoice, `(2**64 - 1) * 10**18` and `10**18` | 2,048 / 1,480 | 2,001 / 413 |
| Invoice, one unit more (rejected) | 2,048 / 1,480 | 60 / 60 |

These are selected examples with sufficient compute. The additional
widths do not change any of the 49 local model images relative to the
previous bounded implementation.

```sh
python -B -m unittest discover -s tests -p test_bounded_division.py
PYTHONPATH=tests python -B -m test_bounded_division
```

The second command checks the 49 local programs against the matrix
oracles and the control in separate LiteSVM banks. Both sides enable
compact arithmetic, register allocation, private spills, word proofs,
typed ranges and field ranges.

| Program and example case | ELF bytes before / after | CU before / after |
| --- | ---: | ---: |
| Royalty, fractional payout | 2,120 / 2,048 | 212 / 172 |
| Transfer fee, full width | 2,032 / 2,000 | 188 / 182 |
| Governance, entire supply | 2,656 / 2,624 | 232 / 226 |
| Portfolio, under maintenance | 36,080 / 35,960 | 2,603 / 2,534 |

Four images shrank and 45 stayed byte-identical. Of 278 signed cases,
21 consumed fewer CU and 257 consumed the same. These counts cover
local models with sufficient compute. They exclude separate Core replays
and do not establish equivalent behavior at an exhausted CU budget.
