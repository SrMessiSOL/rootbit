# Fixed precision powers

## Contract

Use ordinary checked Rootbit expressions. For a positive word scale S, start with
product S and factor x. Traverse the low bits of the exponent in order in a
bounded loop. On a set bit evaluate floor(product × factor / S) with an
unsigned double word product, then narrow the result to a word. Square and
rescale the factor with its own floor and checked narrowing on **every**
iteration, including the final iteration. Shift the exponent right by one.
Exponent zero returns S. Reject out-of-domain exponents before evaluating
products. Preserve the first error and all earlier checks. A later failure
must roll back account writes.

Reassociation, a single final rounding and dropping the last square are
invalid in general. Compare ordinary checked lowering with optimized code,
an independent integer oracle, and a second application. Measure size and
CU over exponent bit lengths, including zero, dense and sparse exponents.
Track the control path as well as failures.

## Why the substitution is valid

The compact, typed range profile already reduces checked unsigned
double-word multiply, divide and narrow sequences to a ratio. The old
ratio still performs general wide division in a loop. The following
additional proof uses no function name, application ID or scale constant
from the source program.

1. After a checked unsigned subtraction succeeds, its result is bounded
   by its minuend. Keep the original underflow check. This can bound the
   initial factor in expressions such as `(10000 - rate) * unit`.
2. At the loop entrance take the local variables initialized in [0,S]
   from a straight-line sequence. For each scale remove any variable
   with an update outside the set of proved products. Repeat until
   stable. A skipped conditional update preserves the previous bound.
   Discard the proof on unsupported effects or nested control loops.
3. For every surviving pair, 0 ≤ floor(xy/S) ≤ S. This establishes the
   base case and step for all iterations without relying on trip counts.
   The analysis recognizes floor division only. Larger factors, unknown
   assignments and mixed scales retain checked code where proof fails.
4. For S below 2³¹ the product fits in one word. For S = B² with B
   below 2³¹, write x = hB+l and y = kB+m. The exact floor is
   hk + floor((hm + kl + floor(lm/B))/B). The cross sum is less than
   2B²+B, so all intermediates fit in u64. A square needs just one cross
   product. Keep every original floor. The direct call gate excludes
   pinned registers, shared regions and nested expressions.

## Measurements

The pinned finance input generator and `scale.matrix.equivalence` replay
the same successful instructions on every push. Baseline 5f7ea80 and
this revision use the same checked source and compact, register and range
settings. The mode 2 cases below are subsets of the larger rows. This
measures whole instruction CU in local simulations with signature
verification off. The fee schedule includes zero periods.

| Cases | Count | Mean CU before | Mean CU after | Slower |
|---|---:|---:|---:|---:|
| Fixed precision schedule | 3,259 | 1,151.994 | 576.943 | 0 |
| All fee schedules | 10,000 | 501.777 | 314.368 | 0 |
| Fourteen operations | 140,000 | 213.842 | 200.455 | 0 |

The first inlining experiment increased the combined ELF from 10,064
to 10,152 bytes. Keeping the successful subtraction bound in typed
analysis removed one more instruction. The combined ELF is 10,144
bytes (SHA-256 `6f7953fb13fc17cde74c9aa4c648eb779fd0f55a24c218cb85a7b0745350efde`).
Other operations still need the general ratio routine. The mixed program
pays for both implementations. The extra 80 bytes remain a trade-off.

### Independent programs

Run `python -B -m unittest discover -s tests -p test_fixed_powers.py`
and `python -B -m scale.collections.powers > powers.json` followed by
`python -B -m scale.collections.powers powers.json`. The prepaid credit
tests include six scales, exponent zero, a checked underflow, a later
rejection and unbounded inputs that overflow on the last square.
The instrument catalog covers seven configurations. Only the loop
optimization is disabled in its control. CI publishes the results and
both image hashes, including all regressions or ties in the paired data.

| Rows | Writable gauges | Adjustment functions | Selectors | ELF bytes before / after | CU at 65,535 periods | CU on late rollback |
|---:|---:|---:|---:|---:|---:|---:|
| 4 | 1 | 0 | 1 | 2,424 / 1,600 | 2,984 / 899 | 754 / 295 |
| 4,096 | 1 | 0 | 1 | 2,424 / 1,600 | 2,984 / 899 | 754 / 295 |
| 4 | 4 | 0 | 1 | 3,024 / 2,208 | 3,089 / 1,005 | 859 / 401 |
| 4 | 1 | 4 | 1 | 2,520 / 1,664 | 2,996 / 847 | 766 / 291 |
| 4 | 1 | 0 | 4 | 6,048 / 5,440 | 2,984 / 899 | 754 / 295 |
| 64 | 2 | 2 | 2 | 4,096 / 3,296 | 3,023 / 905 | 793 / 325 |
| 4,096 | 4 | 4 | 4 | 8,832 / 8,128 | 3,101 / 953 | 871 / 397 |

90 of 98 signed pairs use fewer CU and eight tie. Increasing capacity
alone costs nothing extra in this direct lookup. Extra writable accounts
need independent validation and updates. Four selectors still duplicate
the loop body. Additional helpers change register allocation and can
reduce spills, so the curve need not be monotone. These data do not
establish general deployment limits, a CU bound for unseen input, or
equivalence when the transaction exhausts its compute budget.
