# Checked dispatch for variable-size messages and compact arithmetic

## Contract before changing code

A quantity such as `(value / 18446744073709551616)` or a fixed-rate
conversion should cost only the arithmetic its denominator requires.
Keep ordinary checked expressions and the original IR. Choose the
physical lowering with `compact_math=True`. Preserve operand failures,
overflow and signed rounding. Never elide an expression with a possible
failure. Evaluate an unknown divisor through the original checked path.
Default builds and the previously measured profiles retain their bytes.
Replay the exact arithmetic option when inspecting machine writes.

A variable number of fixed-stride readings should execute the same
handler at every admissible width. Keep the typed byte array as the
maximum physical capacity. Attach a count policy to the wire recipe.

~~~python
bundle([(1, readings)], decode_first=True, wire_variants=True,
       counted_inputs={readings: ("count", "samples", 2, 1)})
~~~

For `input tag:u8 count:u8 samples:u8[16]`, use a two-byte stride and
require one through eight complete readings. Count and length must agree.
Reject any missing byte, extra byte, overlapping route or out-of-range
access. The program ID starts after the actual message. Absent input bytes
must never be read or treated as zero. Only the final byte array can vary.
Check a fixed layout at the same selector, malformed lengths, account
count, late rollback and the final linked write trace. No behavior may
depend on the source name or application.

## Existing limits

The linker already dispatches exact fixed widths. It currently compiles
a distinct body for each variable-width variant. The compiler already
checks physical array capacity and emits a bounded full division for
two-word numbers. Projection through a word boundary and constant-radix
division can both avoid this general loop. Test independently of the port.

For scalar subexpressions, a literal divisor is known nonzero at compile
time. Successful expressions of the form `x % d` and `x / d` have upper
bounds d-1 and floor((2^64-1)/d). Remove an overflow check for a sum or
product only if these bounds establish that the result always fits.
Keep both operands' own guards. Do not infer anything about mutable locals
from their previous values. Check a constant multiplier by comparing with
its precomputed maximum input before multiplying.

## Finding shared regions across unrelated routes

Putting several unrelated selectors between similar checked bodies should
not force them to ship two copies of a long calculation. The neighboring
four-body search can miss that opportunity. With `match_by_content=True`
and outlining enabled, rank candidates by the number of common unique
instruction windows. Keep a bounded lookahead, require substantial
overlap and reuse the same relocation and write checks. Ranking does
not establish equivalence. Test a separated pair and a near miss with
different failure codes and compare exact linked bytes with the verifier.

## Decisions and checks

Use one count byte in the fixed prefix and a positive stride dividing
the final array capacity. This avoids compiling a handler per count.
The entry guard checks the length, and the array read checks the actual
end even if the declared capacity would permit a higher index. This
recipe does not cover several variable fields or general slices.

The compact wide division emits a projection for a divisor of 2^64.
For positive literals through 2^48, use a radix of 2^32 or 2^16 so
that the previous remainder and the next digit fit in a word. Test
signed endpoints, unknown divisors, overflows and nested failures in
both compiler modes. Keep the 32,000 instruction limit per body.

The optional search scores the next 64 bodies and examines at most ten
with at least 32 common unique windows. Exact comparisons, branch and
frame checks still decide which regions can move. This is a heuristic.
It can miss savings, change call costs or compete with another match.
Measure the finished image and execution costs before choosing a profile.

Run `python -m unittest discover -s tests -p test_compact_families.py`
and repeat with `test_outline.py`. The sensor example checks a fixed
route next to a counted route. An independent adapter batches one to
eight swaps from [the SPL Token Swap curve example](swap.root) using
a local format. A separate calculation checks reserves and output.
Each count also fails at its last swap with the original state intact.

| Counted swap adapter | ELF bytes | Total CU for eight successful batches |
|---|---:|---:|
| Ordinary arithmetic | 17,768 | 42,228 |
| Compact arithmetic and repeated-region outlining | 16,176 | 37,584 |

These measurements use signed LiteSVM transactions. The adapter covers
the curve and local batch format. It does not implement the full SPL
wire protocol or test cross-handler matching. The separate multi-body
regression places equivalent work beyond the original four neighbors.
