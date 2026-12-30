# Preserve checked arithmetic across division by constants

A lot purchase spends the largest multiple of seven within the budget.
On settlement the program records that spend and the unspent balance.
If settlement is denied the entire transaction must roll back.

A separate credit program holds back the last two decimal digits unless
the customer has a waiver. Adding the credit can still overflow. That
failure must take precedence over a subsequent invalid waiver code, and
neither a failed addition nor a late rejection may commit the holdback.

The existing source language already expresses both calculations.

```text
let lots:u64 = budget / 7
let spent:u64 = lots * 7
result.residual = budget - spent
```

The interval for `spent` alone loses its relationship to `budget`. The
original relational pass stops at division and remainder. Enable
`quotient_relations=True` with `relational_bounds=True` on the checked
single-entry compiler to retain this relationship.

## Proof boundary

On every continuing path the left operand is an unsigned word. Its
subexpressions have already passed their checks. For a literal word
`k > 0`, Python AST `/` in this IR denotes integer floor division. The
integer solver's quotient and remainder satisfy
`x = k * (x / k) + (x % k)` with `0 <= x % k < k`. Therefore both results
are unsigned words and neither exceeds `x`. Use the exact expressions at
the evaluation point. Do not insert a domain assumption, change the
division instruction, or apply a later proof to an earlier intermediate.

Unknown divisors and zero terminate this analysis. Branch joins retain
both possible paths. Each account read remains independent unless the
source explicitly saved a local snapshot. The existing solver work limit
applies. A query may remove a check only when its counterexample is
unsatisfiable. Neither signed division nor arbitrary calls or native loop
inductions are covered by this extension.

## Reproduction

In GitHub Actions, use the pinned solver and VM dependencies of the
unified compiler and run
`PYTHONPATH="$PWD:$PWD/tests" python -B -m unittest -v test_quotient_relations`.
The test holds the integrated standalone profile fixed, varies this one
option, rechecks the emitted SMT-LIB queries and compares signed
transactions against independent integer models. Logs include ELF
digests, sizes and paired CU totals. Deliberately incorrect writes on
both builds must be detected. The queries describe checked source
expressions. The VM observations cover specific linked images and inputs.
