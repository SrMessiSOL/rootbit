# Measuring the cost of checked ratios

Two questions motivate this experiment. How much of the size gap lies in
executable code, and how much disappears when both implementations do the
same cheaper arithmetic? An exact answer to the first question is possible.
The second measures sensitivity to a source change, including changes to
register allocation, optimization and layout.

## Original behavior

For a nonempty reserve the rate and the resulting transfer each use one
floor of a wide product divided by a checked denominator. The latter may
be a sum requiring 129 bits. The source already expresses this as
`mul_div_floor(x, y, d[, extra])`. Preserve instruction decoding, account
checks, the first rejection, every balance, fees and rollback in the
[signed ledger](matrix/LENDING.md). The 48 cases include 19 successes
and 29 rejections. Token transfers, interest and the upstream lending ABI
are outside this model. The independent vault deposit and weighted payout
each use one such expression and have their own 74-case signed oracles.

Compare Rootbit's #114 register reuse profile with the stripped, direct
Rust implementation built by the same job. Both target sBPFv3. The Rust
source manually specializes multiplication to 64 by 128 bits, uses a
192-bit dividend and consumes quotient bits in restoring loops. Rootbit's
[word division](WORD_QUOTIENTS.md) selects a small native case or generates
32-bit digits with alignment, normalized estimates, correction and block
skipping. This comparison includes both algorithm and implementation
choices. A separate Rootbit build turns off only `word_quotients` and
replays the unchanged signed cases to measure that tradeoff directly.

## Accounting

* Split both original ELFs into the bytes before the executable segment
  and a disjoint partition of every text slot. Include the continuation
  of a wide literal in its 16 bytes. Only direct r10-relative memory
  operations count as frame accesses. Verify sizes against the previous
  job steps and keep all category deltas, including negative ones.
* For each instruction family, insert a one-CU identity before every
  instruction in that family. Reconcile all increments with the original
  cost for every signed transaction and recheck each receipt. One
  double-slot literal is one executed instruction. The inserted probes
  never enter the size comparison.
* Count disjoint occurrences of exact repeated windows of six complete
  instructions, scanning from low to high PC. Preserve register numbers,
  displacements, offsets and both halves of literals. The bytes beyond the
  first copy describe repetition only. This deliberately misses some
  overlaps and does not establish that a region could be shared.

## Compile-only controls

In temporary sources, replace a selected ratio with the checked u128 sum
of **all** its operands. Both implementations still consume the numerator
factors and denominator terms. An overflow of the sum is a checked error.
Keep the outer casts, result uses, account accesses and surrounding source.
Measure the rate site alone, both alternatives of the output site together,
then both stages. The change in the gap when replacing both stages includes
both division and multiplication, guards and any downstream optimization.
Report the interaction between the single-stage changes instead of assuming
the two deltas add up. Repeat the replacement on the two other Rootbit
programs as independent size controls. These artificial programs compute
different answers. They are never executed or exported as candidates.

## Replay

Use the `reserve` job in [the arithmetic workflow](../.github/workflows/quotient-prefix.yml)
at the reviewed head. After `reuse_ledger`, the job runs the following
command in its harness checkout using the same pinned Rust platform,
VM and Python versions.

```sh
PYTHONPATH="$PWD:$PWD/tests" python -B -u -m scale.matrix.size_attribution ../results
```

The job uploads `size-attribution.json`, original ELFs, toolchain details,
inputs and per-case receipts in the same artifact. Each size control records
its source and image digests. The original Rust source must reproduce the
existing peer byte for byte before any synthetic source is compared.
