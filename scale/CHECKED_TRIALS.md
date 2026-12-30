# Arithmetic proofs and register reuse on the unified compiler

For a lot purchase, the rounded amount spent must never exceed the budget.
For a credit, a retained amount must be covered by the original payment.
An overflow or failed settlement must preserve the original failure order
and roll back all attempted writes. Both programs already have ordinary
checked Rootbit expressions. Neither requires new syntax.

The control is the [unified experiment](UNIFIED_CHECKED.md) at
`dde90cf76ed637b6a69bcbff7d57d4ff9e291f60`. Two independent flags
default to false. [Quotient relations](QUOTIENT_RELATIONS.md) extend
proofs in checked scalar programs. [Source reuse](SOURCE_REUSE.md)
targets repeated frame traffic after register allocation.

## Reproduce in GitHub Actions

The draft targets `experiment/unified-checked`. Run all workflows on the
same head. They pin the runtime, solver and peer toolchains. Retain each
input and output hash with its profile. Repeating a transaction across
profiles does not increase the number of distinct cases.

* The [matrix](matrix/checked_trials.py) rebuilds the signed #113
  revision in an independent checkout. It checks the full control
  rows including every ELF hash, signed input and outcome against the
  candidate with both new flags disabled. It takes the previous profile,
  adds each option separately, then enables both. Keep the program,
  lowering policy, signed transactions, error order and state fixed.
  Reject any individual CU or ELF size increase. The 49 programs,
  direct-ABI peers, native loops and wrong-store controls are separate.
* The [direct-ABI replay](relational-experiment/unified_peers.py) checks
  both integrated and combined images against the same contracts and
  inputs as the Rust and Lean peers. Recheck each linked solver query.
  The earlier exact guard-deletion experiment remains a separate control.
* The checked division examples use all four flag combinations,
  independent integer oracles,
  late failures, invalid arithmetic and deliberately wrong writes.
  The frame tests include synthetic instruction streams. Interpreter
  observations are separate from signed LiteSVM costs.
* The [ledger](matrix/reuse_ledger.py) and [Core](matrix/scalar_core.py)
  compare dispatch images with and without register reuse. Relational
  bounds are a standalone option and are never enabled for dispatch.
  Keep the previous images and their linked checks. The current Core
  controls are the 23-selector application and the 254,960-byte
  [integrated image](https://github.com/SrMessiSOL/rootbit/actions/runs/52836216179).

No change to application sources, default optimization policy, account
formats, generated clients or the published compiler is implied.
