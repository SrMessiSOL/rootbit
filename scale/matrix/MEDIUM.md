# Medium benchmark contracts

## Observable outcomes

Use independent local examples of the developer-facing language. Every
transaction must check one signed writable owned account. Compare the
entire packed byte sequence after success, the first error on rejection,
unchanged state on rollback and the absence of CPI. Elapsed times, slots
and prices are explicit fixture inputs. These programs exercise arithmetic
and state transitions with a small local ABI. They make no claims about
official instruction compatibility, external signers or deployment.

The [transfer](https://solana.com/developers/docs/tokens/basics/transfer-tokens)
and [burn](https://solana.com/developers/docs/tokens/basics/burn-tokens)
workloads select balance, supply and precision checks from SPL Token.
Use integer identifiers where an integration would require full public
keys. Freeze state, delegation, wrapping native SOL, token extensions and
the full account authority interface are outside the two models.

| ID | Operation | Rule to preserve | Negative control |
|---:|---|---|---|
| 21 | SPL TransferChecked subset | Match mint and precision, conserve both balances | Destination overflow after debit |
| 22 | SPL BurnChecked subset | Match precision and reduce held quantity and supply equally | Insufficient supply after debit |
| 23 | Ascending auction | Final slot excluded, refund the previous winning bid | Late bid or insufficient increment |
| 24 | Lot sale | Sell whole lots at quoted price and debit inventory | Stale quote or insufficient inventory |
| 25 | Royalty | Divide by 10,000 retaining the exact remainder | Invalid rate or unrepresentable payout |
| 26 | Limit order | Fill up to the available quantity and accumulate proceeds | Price below floor or late arithmetic failure |
| 27 | Price observation | Bound age and width in basis points | Future, stale or uncertain input |
| 28 | Linear vesting | Floor unlocked allocation, pay only the difference | Early or repeated claim |
| 29 | Time-weighted price | Accumulate old price times elapsed slots before replacing price | Out-of-order sample |
| 30 | Staking distribution | Floor the claim by stake weight and track rounding dust | Invalid stake or exhausted epoch |
| 31 | Rolling inventory | Replace the next item, update the sum and wrap the cursor | Bad index or underflow |
| 32 | Three-feed median | Sort by value and check spread against a configured cap | Excessive spread |
| 33 | Batch calibration | Increment only the selected half-open slice | Revert earlier increments on overflow |
| 34 | Signed ledger | Adjust one active nested 128-bit entry | Out-of-bounds or overflowing delta |
| 35 | Payroll | Distribute signed instructions to a contiguous employee range | Exhaust the pool on a later worker |
| 36 | FIFO dispatch | Consume the head item and retain the suffix in order | Empty dispatch or capacity mismatch |
| 37 | Depot reservation | Sum per-bin withdrawals and cap aggregate volume | Revert earlier bin writes on shortfall |
| 38 | Risk window | Scale signed observations and add per-item bias | Invalid slice against a logical bound |
| 39 | Dual rate limit | Refill independently, retain fractional carry and debit both | Second bucket refuses after first succeeds |
| 40 | Timelock | Record, execute or cancel delayed transfers and policy changes | Early execution, wrong destination or failure after withdrawal |

## Design and prior support

Prefer ordinary typed arithmetic, explicit checks, bounded loops, slices,
packed fields and existing record methods. Keep the current royalty,
calibration, signed ledger, risk window, dual bucket and timelock sources
unchanged. Provide dedicated Rootbit sources for the other operations.
Use Python arbitrary-precision integers, list operations and independent
expected error vectors. A proven range may shorten generated code. The
compiler must still evaluate failing operands, respect the order of checks
and preserve state on late failure. A report records each program once,
with all of its success and rejection samples under that program.
