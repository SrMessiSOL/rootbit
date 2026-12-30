# Skipping zero quotient digits

## Expected behavior

Use the existing checked Rootbit expression `mul_div_floor(x, y, d)` or
`mul_div_floor(x, y, d, extra)`. Evaluate operands once in source order.
Return floor(x times y divided by the full denominator), or fail with
error 11 on a zero denominator or a result above the u128 maximum.
Preserve narrowing errors, first failure, writes, calls, fees and rollback.

The general lowering in rb/fraction.py already preserves the full 256-bit
product and the carry into the 129th denominator bit. It shifts and
subtracts for 128 rounds. The code generator's wide_ratio option runs
after this lowering. A separate constant scaling path is unchanged.

## Experiment and invariant

Set `skip_quotient_zeros=True` with `typed_ranges=True` on a checked
dispatch bundle. This is an experimental source lowering option. It has
no effect on an existing IR blob. Keep it off by default.

After the usual fit check, the restoring division register is a remainder
R smaller than the nonzero denominator D, followed by 128 low bits.
Set B to 2^32 and take the next digit u. If R times B plus u is strictly
less than D, the next 32 quotient bits are zero. Every shorter prefix
also stays below D. No subtraction would occur, so one descending shift
of the combined register and a zero low digit give the identical state.
Compare the extra top word separately and include all four or five
denominator words. Equality must go through normal division.

The numerator and denominator are private words. Only the shift and
counter change between prefix checks. At most three successful shifts
leave 32, 64 or 96 regular rounds. A first failed comparison leaves all
128. Neither overflow checks nor the final narrowing move. This argument
covers the transformation, not a proof of the compiler or the linked ELF.

## GitHub Actions evidence

Use the [workflow](../.github/workflows/quotient-prefix.yml) on the signed
candidate. The compiler control is 5ed6346e and the harness comes from
#105. Rebuild Rust twice, replay identical ledger histories, require both
old Rootbit profiles to reproduce the pinned compiler's bytes and change
only the prefix setting. Report any per-case regressions and ELF growth.

Run the rebate and pool programs with exact Python integer expectations,
word-boundary quotients, denominator carry, zero, overflow, late failure,
two-instruction rollback and a shared wrong-result control. The pinned
runner uses Python 3.13, solders 0.29.0, Z3 4.13.4.0 and seed 11841.

~~~sh
PYTHONPATH="$PWD:$PWD/tests" python -B -m test_quotient_prefix --out "$RUNNER_TEMP/quotients.json"
python -B -m scale.matrix.quotient_prefix ../results
~~~

The second command consumes the peer build and the original comparison
from the same job. The artifact contains per-case results and hashes.
Measure code size separately from execution savings. Large quotients can
pay for the comparisons without skipping any rounds. No defaults, releases
or deployed programs change.
