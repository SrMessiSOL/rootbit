# Trade promises on the pinned Lean Core comparison

Write the intended behavior before looking at cost. Two owners trade
opposite positions on two distinct active markets at a unit mark, with
zero fees, fresh prices and no lending changes. In this fixture, the
maintenance and initial margins for size `n` are `ceil(n/125)` and
`ceil(19n/500)`. Test the boundaries of rounding, the last affordable
unit and a late error after prior fills.

| Promise | Expected observation | Evidence boundary |
| --- | --- | --- |
| OnlyIf | Reject a missing owner signature. An increase requires both owners to cover initial margin. | Inspect selected signed rejections and both one-unit deficits at each boundary. |
| Works | Fully funded openings, increases, reductions and closes in this fixture must succeed. | Keep the wider request to accept every Lean-valid market count visible even when it fails. |
| Effect | Each owner's free cash plus locked cash is conserved. Record the opposite fills. A rejection restores the initial application accounts, with the payer still charged. | Check the arithmetic model separately. Execution evidence depends on the pinned harness comparing whole accounts, first error and fees. |

For each increase to `q` and `q+1` compare three executions of exactly the
same signed transaction. The initial accounts must differ. With the
required collateral it commits. Reducing either owner's cash by one unit
must reject instruction index 1. An extra reduction after closing must
reject index 4. Keep all 48 histories separate from the 41 market-count
probes and from the pinned score. A third supplied market and a third
active position are distinct tests. Oversized messages are measured
offline and never submitted.

Re-run those same 48 signed histories on packed, wide and clear
images. Preserve the initial account digest, signed transaction, oracle,
failure index and reference CU. Reject any higher Rootbit cost per
transaction between adjacent images. Report bytes and CU for each
stage even when a particular change gives no savings.

## Independent model

For one side in a static-mark rebalance let `free` and `old` be its
previous cash and locks. The new lock is the sum of maintenance on the
two new absolute sizes. Deduct additional locks from free cash or release
the difference. Given nonnegative balances with a combined total fitting
one u64 and enough to meet the new initial margin, the result must fit a
u64, cover the new locks and preserve that owner's total. Apply this
separately to each owner. The model assumes sizes in 0 through 10^9 and
the two rates above. It excludes fees, transfers, price changes and PnL.
Check the negation with Z3 over mathematical integers. Require a
satisfiable domain and an unsatisfiable negation.

This proves only an arithmetic implication for the model. No translation
from that model to the ELF is assumed. Neither a successful sample nor
the algebraic implication establishes a universal handler promise.

## Reproduction

After the [signed matrix](README.md) run, execute the following in the
same checkout and trusted report directory.

~~~sh
python -B -m scale.matrix.lean_promises --out ../report
~~~

The report uses `lean-scan.json` from [the pinned control](lean.py)
and [the additional trading histories](LEAN_TRADING.md). It rechecks
input identities, case coverage and costs without rerunning the VM.
`lean-promises.json` binds to that input by digest. The source report
stores input digests and outcomes, so a fresh signed replay is still
needed to independently check account bytes. Keep the 830 strict
matches as the only ranked cohort even when 22 additional errors
match on the experimental link. No particular runtime savings are
required by the economic promise. All observations assume enough CU.
