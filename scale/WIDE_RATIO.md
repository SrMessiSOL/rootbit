# Checked high products and single-rounding division

Keep the same public syntax. A meter accumulates units times elapsed
time into a two-word reading. A separate apportionment program deposits
the floor of a weighted share and rejects a zero divisor or a quotient
beyond one word. In either program a later rejection must roll back the
prior write. Verify the complete account against an independent integer
calculation. Exercise carry, exact and inexact division, bit 31, bit 32,
bit 63 and the largest word.

~~~text
let reading:u128 = u128(units) * u128(elapsed)
let share:u64 = u64(u128(total) * u128(weight) / u128(denominator))
~~~

Existing typed ranges recognize the complete two-word product and an
immediate narrowing division. At present a high product saves two
registers and computes both cross terms even when both operands fit in
32 bits. Every call to the shared floor division helper pays for a
rounding-mode branch, even when no other mode occurs.

Experiment with `wide_ratio=True` alongside `typed_ranges=True`. Keep the
option off by default. For the exact product of two already evaluated
scalar words, reserve one fewer saved register at a top-level binding.
Use the original path when scratch registers can contain live values.
Return high word zero when both upper halves are zero. Keep any input
conversion and operand failure in its original position. For a shared
ratio procedure called only in floor mode, omit rounding-mode selection
while keeping both the zero-divisor rejection and the high-word bound.
Retain the original helper on mixed callers, including scaled powers.

The multiplier identity uses `B = 2^32`. Write `x = aB + b` and
`y = cB + d`. Both `u = ad + floor(bd/B)` and `v = bc` fit one word.
The high word of `xy` is `ac + floor((u + v) / B)`. If `u + v` wraps
at `B^2`, add `B` to `ac` to compensate for its lost carry. The result
fits because `xy < B^4`. No dynamic safety check is elided for a
division with a possibly zero divisor.

Measure the unoptimized build, the prior typed profile and the optional
profile with identical signed transaction inputs. Changes apply to
checked word arithmetic independently of any protocol name.

## Local LiteSVM observations

Run `PYTHONPATH=tests python -m unittest test_wide_ratio`. The typed
profile sets `typed_ranges`, `register_alloc` and `word_proofs`. Each
row uses the same input for all three images. Let M be 2^64 - 1.

| Case | Unoptimized | Typed | Typed + wide_ratio |
| --- | ---: | ---: | ---: |
| Meter ELF bytes | 2520 | 872 | 856 |
| Meter CU for 1 times 2 | 253 | 77 | 59 |
| Meter CU for M times M | 256 | 77 | 74 |
| Share ELF bytes | 3256 | 1648 | 1576 |
| Share CU for 1 times 2 over 1 | 293 | 89 | 88 |
| Share CU for M times M over M | 1261 | 123 | 122 |
| Share CU for M times M over 1, error 11 | 286 | 78 | 77 |
| Share CU for 1 times 2 over 0, error 11 | 238 | 55 | 55 |

The shared floor division improvement is mostly in code size. Removing
the mode branch saves one executed instruction on the success path.
