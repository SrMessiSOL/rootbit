# Direct trade at the third market

## Contract before measurement

Exercise the pinned
[direct trade handler](https://github.com/aeyakovenko/percolator-lean/blob/54c7ebe641d4ea6b3f3f0e343fb0c023d74c83cd/Percolator/Core/Impl/Trade.lean)
without changing the application or its reference image. Selector 11
takes five fixed roles, then one writable account and an 18-byte order
per market. Each portfolio has eight slots. A zero quantity merely
looks at a market. The linked Rootbit subset accepts at most two
markets. A third market fails even if no position there is requested.

Start from two empty 904-byte portfolios, signed by their owners.
Keep the fixed mark at one unit, zero fees, and the original interest
indices. For a matched pair of size `q` each market writes opposite
positions with maintenance `ceil(80q/10000)` and initial margin
`ceil(380q/10000)`. Locks equal maintenance. Both traders conserve
free cash plus total locks. A full close clears the slot. Preserve
unrelated account bytes, including both nonzero matcher keys. A late
failure must undo previous instructions in the same transaction, with
only the payer fee charged.

Exercise rounding thresholds, collateral exactly sufficient and one
short, enlargements, reductions and closes. Reuse the pinned checker
and its independent model for two-market histories. Compare the same
signed histories under the original and new linked bytes. Sweep the
number of markets separately from active positions. Recompute the whole
expected state for simple openings using the record contract above,
including unused market accounts. Check the exact failure index, error,
balance, log and CPI observations. Cap submitted messages at 1,232
bytes and record the first oversized transaction before execution.

Keep all of these diagnostic histories outside the pinned score. In
particular, a rejected three-market call cannot count as a compute win
against a successful Lean execution. A discrepancy describes the tested
domain of two existing programs and gives no basis for a compiler rule
specific to one of them.

## Observations

The two-market sweep has 24 matching commits and 24 matching late
rollbacks. The separate count sweep has two commits on both programs,
two ninth-position requests that both reject with `InvalidArgument`,
and 37 inputs accepted only on Lean. The shared rejection does not
establish support for nine markets. Both transaction indices and all
unchanged accounts are checked. The 37 discrepancies are variations
of the already-known third-market gap.

At two active positions and three required signatures, the legacy
message fits 15 passed markets at 1,229 bytes. Passing 16 takes 1,280
bytes. An additional two-market fill beforehand brings those limits
to 14 at 1,225 bytes and 15 at 1,276 bytes respectively. No oversized
transaction was submitted. These limits depend on this message layout.

Run `python -B -m unittest discover -s tests -p test_lean_trading.py`
to check the local oracle. The [linked profiles](LINKED_PROFILES.md)
publish the final candidate's measurements in `lean-scan.json` under
`linked_profiles[-1].trading`. All transactions run in local LiteSVM.
