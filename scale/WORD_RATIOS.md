# Checked word ratios

## Contract before implementation

Compute `u64(u128(x) * u128(y) / u128(d))` with one rounding step, along
with its ceiling and strict variants. Preserve the account write, the
first observed error, rollback and all previously observable intermediates.
Use the same expression in independent area conversion and fee allocation
programs. Zero divisors, strict decrement of zero and quotients that would
not fit a word must still reject. Do not remove checks on arbitrary
expressions, change the public ABI, change syntax or infer bounds from
successful samples.

The checked range pass already recognizes complete products and narrows
them to one of three ratio calls. It can use ordinary scalar arithmetic
when the adjusted product fits one word. A wider product still calls
the general routine, with argument staging, limb arithmetic and variable
divisor normalization. Test whether a smaller shared lowering suffices
for all three modes and whether proven stable arguments can go directly
to call registers. Restrict changes to optimized checked programs with
typed ranges. Preserve control builds and the outlined benchmark.

Require signed independent boundary transactions, oracle comparisons,
and a previous-compiler comparison on identical inputs. Count larger
images and slower cases separately. Keep uncertain paths unchanged.

## Lowering and stopping conditions

The [existing recognizer](CHECKED_WIDE.md) must accept the entire checked
sequence first. Keep the original path for outlined builds. This avoids
changing the relative value of call sites in a separate code sharing pass.

For a fixed positive divisor `d < 2^31` and a word `y <= d`, write
`x = q*d + r`. The exact expression is `q*y + round(r*y/d)` for either
floor or ceiling. The intermediate `r*y + d - 1` is strictly less than
`d*d`. Also `q*y <= q*d` and `ceil(r*y/d) <= r`, hence neither the
products nor the sum can overflow u64. The bound on either factor must
hold at the actual use on the current path. A prior branch with no bound
on the other path does not suffice. A strict decrement is excluded.

For other products the shared routine reuses the existing fused
base-2^32 multiplication, carry correction and two-digit division.
Keep the immediate zero-divisor rejection. Relying on the later quotient
check alone would charge for multiplication on this failure path.
For the ceiling adjustment, adding a positive word and then decrementing
cannot overflow u128 because `MAX_U64² + MAX_U64 < 2^128`. Strict mode
must still reject a zero product. The adjusted high word must be less
than the divisor before producing a word result.

When `d >= 2^32`, the normalization factor
`k = floor((2^64 - 1) / d)` is a positive 32-bit number. If `d >= 2^63`,
`k = 1`. Otherwise `k*d > 2^64 - 1 - d` has bit 63 set. Since the
adjusted numerator is less than `d*2^64`, scaling both sides cannot
overflow the two-word numerator and does not change the quotient. Smaller
divisors use the existing two one-word digit steps.

Direct operand staging needs a complete top-level checked `let` with
no pinned registers. Only constant words, local slots and u8 or u64
instruction inputs qualify. These reads have no observable effects,
so exchanging the factors is valid. No reused address depends on
another argument register. Account pointers reside on the stack or
in r6 through r9. The native ABI treats r1 through r5 as scratch here.
If r0 is the instruction data pointer, restore it from the dedicated
prologue slot after the successful call. More complex arguments and
nested callers retain the prior staging. General u128-by-u128 division
and signed arithmetic are outside this change.

## Replay

Run `python -B -m unittest discover -s tests -p test_word_ratios.py -v`.
The [signed cases](../tests/test_word_ratios.py) include quotient overflow,
two corrections in both digits, a late failure after a write, an earlier
custom error, branch joins, live locals across loop iterations, and a read
of the original input after a call. Each checks the old and new receipts
against the same unbounded integer model.

| Independent example | Previous bytes | Current bytes | Previous CU | Current CU |
|---|---:|---:|---:|---:|
| Survey, maximum numerator and divisor | 1,984 | 1,608 | 148 | 116 |
| Levy, maximum gross and rate 9,999 | 2,088 | 696 | 182 | 56 |
| Three estimates, operands 2^32+1 and divisor 2^32 | 2,536 | 2,072 | 470 | 359 |

The first trial reused fused arithmetic alone and saved 280 bytes on
the 14-operation ELF. Direct staging and bounded division saved another
1,120 bytes. Applying the checked word ABI brought it to 10,184 bytes,
but still spilled an input pointer already present on the stack.
Removing the extra save brought it to 10,064 bytes.

The [matched finance replay](matrix/EQUIVALENCE.md) used the 140,000
successful inputs, with unchanged source and typed ranges enabled on
both sides. The control obtained by patching `rb.ratio.checked_words`
to return false reproduced the previous checked ELF digest at
`3fee5c1`. Of the matched successful cases, 80,000 used fewer CU, 60,000
tied and none used more. The five separate rejection controls also passed.

| Metric | Previous | Current |
|---|---:|---:|
| ELF bytes | 12,472 | 10,064 |
| Mean CU | 273.670 | 213.842 |
| Median CU | 155.5 | 141 |
| p95 CU | 543 | 419 |
| Maximum CU | 3,503 | 2,721 |
| Mean input-fee swap CU | 459.288 | 294.274 |
| Mean output-fee swap CU | 459.640 | 293.807 |
| Mean fee schedule CU | 627.326 | 501.777 |

The archived Crust implementation uses 10,184 bytes and 154.334 mean CU.
The new checked ELF is 120 bytes smaller but consumes more CU in 136,041
cases, less in 3,771 and the same in 188. The fee schedule still has
the largest mean gap with Crust. These figures cover this arithmetic
workload only. They exclude token execution and network deployment.

| Image | SHA-256 |
|---|---|
| Previous | `55d778b100c4334385615482f5a06c865b53ba765a2017b15dc058005b9f973b` |
| Current | `72171963cf3951158171faa2f3ded400f375bb78584f7b80b0b4c1571ed6a409` |
