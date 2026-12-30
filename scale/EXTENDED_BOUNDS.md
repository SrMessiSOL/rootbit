# Bounds for variable shares and unchanged account fields

An allocation can distribute one share of a total to each member of a
variable-sized group. Its report records the balance after one share and
the amount distributed after excluding dust. Zero members must still fail
with arithmetic error 11. A denied settlement must undo earlier writes.

A separate capacity meter grants up to the remaining capacity and adds
the grant to its usage counter. An overflow of that counter must win over
a subsequent denial. Both errors roll back the entire transaction.

The existing checked language already expresses the two cases.

```text
let share:u64 = total / members
let dust:u64 = total % members
report.afterOne = total - share
report.distributed = total - dust
```

```text
var grant:u64 = requested
if requested > meter.available
    grant = meter.available
end
meter.available = meter.available - grant
```

The [previous pass](QUOTIENT_RELATIONS.md) stops at nonliteral divisors
and treats each field load as independent. The experimental
`extended_bounds=True` option builds on `quotient_relations=True` and
`relational_bounds=True` in the checked single-entry compiler. All three
are off by default.

## Proof boundary

For unsigned words `x` and `d > 0`, both floor division and remainder
produce an integer in `[0, x]`, and the remainder is strictly below
`d`. In the Euclidean decomposition `x = q*d + r`, both terms are
nonnegative and `q*d >= q`. Model each result with a fresh word subject
only to these inequalities after successful evaluation. The pass never
proposes deleting a divisor check. The checked lowerer's `d | 0` denotes
`d`. A zero literal still stops analysis. No nonlinear product or
correlation between two division results is assumed.

Loads of the same fixed, owned scalar field can share a symbolic value
while its storage stays unchanged. The emitted loads still run. A store
evaluates its right-hand side first, then invalidates every recorded
field, including those on different accounts. A branch join keeps a
field only if both arms still have the same symbol. Explicit account
aliases disable field sharing. Unsupported effects, calls and loops stop
the analysis. Only original local snapshots may outlive a write.

The solver checks each proposed arithmetic guard against the facts from
before that operation. Unknown results retain the guard. Replaying the
SMT queries checks these implications under the model. The signed VM
samples check actual binaries on finite inputs.

## Reproduction

Use GitHub Actions with the checked compiler's pinned Z3 and LiteSVM
dependencies. Run `python -B -m unittest tests.test_extended_bounds`
with the repository and tests directory on `PYTHONPATH`. Compare the
combined #114 profile against that same profile plus the option.
The two examples isolate each improvement. The tests print ELF hashes,
size, successful and rejecting CU totals. Independent integer outcomes,
fees, transaction bytes, first error, rollback and deliberate wrong
writes are checked separately from the 49-program matrix.
