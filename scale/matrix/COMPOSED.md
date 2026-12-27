# From a reserve balance to a staked vote

## Contract before implementation

The question is whether the same user can redeem lending collateral, buy
or mint staking shares, lock them to vote and finalize a proposal across
consecutive signed transactions. A rejection after a successful operation
in the same transaction must revert **all** changes, including earlier
handlers' revision counters. State committed in an earlier transaction
must survive. Only the transaction fee leaves the fee payer on a failure.

Keep the existing [lending](LENDING.md) and [governance](GOVERNANCE.md)
entries and their ABIs. One new checked entry takes a selector, expected
proposal revision, position index, cash amount and minimum output. The
existing Rootbit view of a runtime-sized position book should suffice.
Link all five selectors to one ELF. The two ways to enroll share a body.

| Tag | Semantics | Permitted effects |
| --- | --- | --- |
| 0 | Original deposit or redemption | Reserve state and selected position's cash and collateral |
| 1 | Buy staking shares from the desk | Selected position's cash, desk reserves, ballot weight, proposal power and version |
| 2 | Mint staking shares at the vault exchange rate | Selected position's cash, vault backing, supply and manager shares, ballot weight, proposal power and version |
| 3 | Original signed vote | Proposal revision and tally, ballot choice |
| 4 | Original permissionless finalization | Proposal revision, outcome and required threshold |

The trusted setup links one desk and one proposal to the reserve being
tested. Check both public key bindings, the ballot's proposal and both
holder keys before any enrollment. Require the holder signature and
distinct writable desk, proposal, ballot and book. New weight locks
permanently to the ballot in this fixture. Close enrollment after the
inclusive deadline or on the first vote, whichever comes first. No weight
may be purchased between votes. The power used to finalize is the sum
of locked shares, excluding desk inventory and manager fees.

For the one-way cash-to-share swap, the pool keeps the entire input.
Price the output using input less a fee rounded down, minimum one when
the rate is positive. Use constant product with output rounded down.
Minting instead credits backing and mints the floor of amount times
supply divided by backing. Pay the ceiling of the manager's share from
the newly issued shares. Rates are per ten thousand, strictly below the
denominator. Reject zero or unaffordable inputs, invalid rates or empty
reserves, zero output, overflow and a result below the caller's minimum.
Check the minimum after writes to exercise VM rollback.

## Independent observations

Run `python -B -m scale.matrix.composed --out report` with the pinned VM
and solver. Use exact Python arithmetic and the existing reserve and
ballot rules to derive the expected post-state. Compare every account
byte, private markers and padding, balances, owner, error and failing
instruction. Check no CPI, log or return data against the expected
empty effects. On every committed prefix verify cash conservation,
reserve collateral, backing shares, pool product and vote totals. Replay
the same signed transactions across compiler profiles. Keep outcomes
and per-case costs in `composed.json`. Report successful and rejecting
CU separately. Check linked dynamic writes against the account headers
and record strides. The local proof covers those sites only.

Vary supplied record capacity between 2, 32 and 1,000 without changing
the work or transaction. Separately use the last valid record, invalid
indices, different active users and increasing instruction counts. Locate
the first transaction over the fixture's 1,232-byte budget offline.
Keep all these data outside the original matrix score.

This is a local ledger model inspired by rows 42, 43, 45 and 46.
Preallocated accounts, one ballot per participant and a unique desk
are setup assumptions. There is no rewards engine, unlocking, token
custody, delegation, stake-program integration or upstream parity claim.
Use only the local test keys with LiteSVM.

## Compiler profiles

All images use typed ranges, compact arithmetic and decode-first dispatch.
The optimized image adds register allocation, compact scanning and
predicates, signed words, literal reuse and word proofs. The packed image
also enables packed reads and loop exits. The ratio image changes only
`wide_ratio` relative to packed. Compare each receipt and the report of
the exact linked sites before accepting size or cost measurements. Keep
the trial if a later policy regresses and fail CI after writing its data.
