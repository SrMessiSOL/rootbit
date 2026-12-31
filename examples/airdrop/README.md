# Individual SPL distributions

A maker funds a campaign once, allocates different amounts to named wallets and pays the rent for each entitlement. Each recipient signs for their own exact grant and chooses an initialized token account they control. The maker cannot cancel an active grant. The campaign ends at a fixed slot, when the maker can recover unclaimed funds and close the custody account.

This example uses classic SPL tokens, disposable signers and a local LiteSVM bank. There is no RPC, deployment or real payment.

## Run in GitHub Actions

Use the matching installed Developer Preview CLI with Python 3.13 and the pinned solders wheel in `tools/security/litesvm.lock`. In this directory run the following in a fresh job.

~~~sh
rootbit doctor
rootbit bundle
rootbit bundle --check
python -I -B replay.py "$RUNNER_TEMP/distribution.json"
~~~

The project map selects the unified experimental profile. The bundle contains the linked ELF, manifest, ABI files and a typed instruction builder in `build/index.ts`. The replay independently constructs every instruction. Its report includes the ELF digest, solders version, transaction digests, balances, grants, status, first failed instruction, fees, compute and CPI counts. Use an unused report path.

## Contract

The campaign PDA uses the UTF-8 bytes of `drop`, maker key and little-endian u64 campaign ID. Its classic associated token account (ATA) holds the deposited tokens. The entitlement PDA uses `grant`, campaign key and recipient key. The fixed 25-byte instruction contains a one-byte selector and three little-endian u64 values named `id`, `amount` and `until`. Amounts are raw token units and deadlines are slots.

| Selector | Handler | Authorization and effect |
| --- | --- | --- |
| 0 | [Fund](0_fund.root) | Maker signs. Create the custody ATA with the ATA program first, optionally in the same transaction. Deposit a positive amount before expiry and pin custody and deadline. |
| 1 | [Allocate](1_allocate.root) | Maker signs before expiry. Reserve a positive amount within the free budget and create a fresh ticket for this campaign and recipient. |
| 2 | [Claim](2_claim.root) | Recipient signs before expiry. Require an unspent ticket and its exact amount. Zero it, reduce remaining principal and transfer to the recipient's same-mint token account. |
| 3 | [Settle](3_settle.root) | Maker signs at or after expiry with amount zero. Sweep the full ATA balance to a maker-controlled token account, recover custody rent and mark the campaign closed. |
| 4 | [Retire](4_retire.root) | Maker signs after settlement with amount zero. Close the paid or expired ticket to its original rent payer. |

The 64-byte campaign stores the custody key, remaining principal, free budget, deadline and closed flag. Each ticket stores a single u64. While active, remaining principal equals free budget plus all unspent tickets. Unsolicited deposits increase the ATA balance without increasing the budget. Closed campaigns retain their 64-byte record and its rent to prevent reuse of an ID, even after all tickets are retired.

For example, use the generated TypeScript instruction builder with the campaign's program ID, resolved account addresses and the amount recorded in the ticket. The payee must sign the resulting transaction.

~~~ts
import { instructions } from './build/index.ts'

const ix = instructions.claim(programId,
  { maker, state, payee, ticket, custody, wallet, spl },
  { id: 7n, amount: 100n, until: 500n })
~~~

## Evidence and limits

The replay checks every tracked account including rent and ownership, the fee payer, total token supply, exact inner instruction bytes, order and privilege-dependent outcomes. A failed second claim must revert the first payout. An over-budget second allocation must revert the first ticket. The suite also checks duplicate grants after payment, wrong recipients, unsigned requests, stale deadlines, the last claim slot, settlement at expiry, unsolicited tokens, reopening and a second campaign paying two recipients in reverse order.

Application errors include 7301 (wrong deadline), 7302 (invalid amount), 7303 (slot outside the window), 7304 (insufficient budget), 7305 (already claimed), 7306 (wrong grant amount), 7307 (wrong campaign phase) and 7308 (destination authority). The account and PDA checks can reject earlier.

This design spends one account per recipient. Each instruction accesses a fixed number of accounts. Provisioning and retirement cost grow with recipient count. The maker selects the recipients and must supply correct, signable addresses. There is no proof of off-chain eligibility. The fixture assumes a normal initialized classic mint and available destination token accounts. It covers two deterministic histories in a test VM. It provides no production assurance, on-chain deployment, vesting or Token-2022 support.
