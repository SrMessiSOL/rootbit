# Signed profile transitions and Anchor SOL transfers

## Promises checked by the examples

- **OnlyIf**. Closing a profile requires the signer who derives its
  canonical PDA, a writable program-owned profile and a writable user.
  Native and Pinocchio take a third System account. Anchor also checks
  the account discriminator and stored user. Updates use the same PDA
  and signer as closure. Transfers require a signer, two distinct
  writable roles and a System-owned recipient. A direct debit requires
  a program-owned source. A CPI checks the System program.
- **Works**. With sufficient funds and compute, close a Native address,
  Pinocchio address or Anchor profile in the declared layouts. Update a
  Pinocchio address once or twice and allow closing immediately after
  updating its base layout. Allow exact SOL amounts by either route.
- **Effect**. Closure refunds every lamport to the signer and the account
  disappears at transaction end. Update replaces the 49-byte address
  and preserves any 12-byte suffix. Each transfer debits and credits
  precisely the argument amount. Only the System route issues a CPI.
  A subsequent failure reverses previous writes and balance changes.
  A separate fee payer pays for all signatures even on failure.

For Anchor token transfers and issuance, the associated token accounts
must already exist and be bound to the declared SPL mint and holders.
The sender signs both operations. The mint has two decimals and the
scaled amount must fit u64. Transfer moves precisely 100 base units per
whole token and leaves supply unchanged. Minting credits the recipient
and increases supply equally. The classic Token program enforces balance
and mint authority. A late rejection rolls back both balances and supply.
Each reached token CPI must have the prescribed keys, payload and depth.

## Creating a Favorites PDA

The signed user funds a fresh, writable PDA derived from the literal
`favorite` and their public key. Native uses the canonical bump. The
Pinocchio payload supplies the bump explicitly. The cases use the canonical
bump for both. Given sufficient balance and compute, a successful call must
fund precisely the VM rent minimum, assign the PDA to the tested program
and preserve the exact payload after its selector and optional bump.
The expected System CreateAccount invocation checks both keys, amount,
space, owner, depth and position. A missing System account aborts the
transaction, including after a successful creation. A wrong PDA rejects
without issuing a CPI.

The Native subset encodes a u64 with an empty Borsh color and no hobbies
(16 bytes). Pinocchio uses the raw 80-byte layout. Each runs zero, 17 and
the maximum u64, two individual failures and one late rollback. Excluded
cases include arbitrary strings, other bumps, existing accounts, insufficient
funds, unsigned users and retrieval. A separate test compares the explicit
bump option with compact scanning on Pinocchio. Its compute gain comes with
a larger image and remains outside the paired totals.

## Four additional Anchor instructions

The [independent fixtures](anchor_basics.py) derive Anchor selectors from
the published handler names. The following are restricted scopes. All
require the declared account roles, valid instruction discriminator and
sufficient compute and funds. Each rollback fixture succeeds once and
then rejects a missing account or changed discriminator at instruction 1.
An observed System CPI remains in the trace even when its effects revert.

| Route | Admission and supported inputs | Exact successful effect |
| --- | --- | --- |
| Create system account | Writable payer and fresh destination both sign. Borsh name and address are empty. | One System CreateAccount CPI charges the 8-byte rent minimum and creates eight zero bytes owned by System. |
| Initialize rent vault | Writable signer and an existing system-owned rent vault at the canonical PDA. | One System transfer of the supplied lamports per call, including zero. |
| Increment visits | System user, program-owned writable PageVisits with a valid stored bump and count below u32 maximum. The user need not sign. | Increase the count once per call, preserving the discriminator and bump. |
| Set favorites | Signed writable user and an existing valid 344-byte Favorites PDA. Current and new color and hobbies are empty. | Replace only the number. Preserve all 320 padding bytes. |

The tests omit arbitrary string lengths, overflow, initial creation of the
Favorites or visits PDA, rent vault spending and simultaneous independent
faults. Extra calls, altered CPI bytes, account changes outside the model,
a different first error or a different fee fail the comparison.

## Calling Lever and configuring a transfer switch

For [Anchor Hand](transition_hand.root), a writable 16-byte PowerStatus
account owned by the original Lever must have a valid discriminator and
boolean. Each valid one-byte ASCII name causes exactly one SwitchPower
CPI to the same upstream Lever in both runs. The original ELF is loaded
by path and checked against the inventory. The expected state flips the
boolean once per invocation and preserves seven padding bytes. Invalid
input, a missing account or the wrong owner rejects. Late failures must
revert the earlier toggle and preserve the observed CPI trace.

For [Switch](transition_switch.root), a signing admin must match the
configuration PDA. The switch PDA must derive from the writable wallet.
The supported account already exists. Each success replaces its stored
wallet and boolean, leaving the configuration and wallet untouched.
Invalid flags, wrong addresses or authorities reject. A late bad flag,
missing System account or unknown selector must revert the prior update.
This covers configuration only. Initial allocation, actual hook execution
and Token-2022 transfers are outside the comparison.

## Rate-limited SPL withdrawals

* **OnlyIf**. A signing administrator, a program-owned initialized vault,
  its associated source, a destination of the same mint and the classic
  Token program participate. The amount is positive. Every bucket must
  cover its debit and the Token program must authorize the transfer.
* **Works**. Start from two valid buckets, each charging either one unit
  per withdrawal or the token amount. For positive elapsed time, divide
  capacity times elapsed plus the prior carry by the refill window.
  Add the quotient up to capacity. Preserve the remainder unless full.
  Never move the clock backwards. Debit both buckets exactly once.
* **Effect**. Verify the whole vault, token balances, signed transfer
  payload and unchanged accounts. Roll back both debits and the clock on
  a failed token CPI. Rejecting the second or third call also reverts all
  earlier transfers. The fee payer retains only the fee debit.

The [common body](withdraw_buckets.root) runs behind two exact ABI headers
in [rates.py](rates.py). An independent Python model uses arbitrary
precision integers. The VM clock is zero and the input timestamps span
past, present and future. Tests cover both bucket orders, refill once
per transaction, saturation, carry, a product wider than 64 bits, positive
elapsed intervals, failed CPI and insufficient allowance. Both ABIs use
initialized canonical vaults with distinct writable token accounts.
Signed time differences, malformed records and aliasing outside the
fixtures remain unproved. The stricter PDA and mint checks in Rootbit
can reject inputs before the Pinocchio program would.

## Token configuration and permissions

[Five other instruction subsets](token_config.py) exercise these effects.

* AMM creation uses the ID-derived account and precisely the rent minimum.
  The designated administrator can differ from the payer. An invalid fee
  after creation must undo the System CPI. Pool operations are excluded.
* The airdrop administrator replaces the stored 32 bytes before any claim
  on the correctly derived state and initialized SPL mint. The claim
  instruction and proof verification are outside this comparison.
* A signed, stored authority replaces the external delegate address and
  preserves the nonce. This covers neither signature checks on withdrawals
  nor downstream transfers.
* Anchor wallet removal closes the wallet-derived entry and refunds all
  lamports to the configuration authority. Pinocchio unblocking also
  decrements the global counter or rejects underflow. All successful
  inputs use canonical, initialized entries. Rootbit explicitly verifies
  both PDAs on the Pinocchio path, while the original uses the stored
  configuration and entry layouts. The sampled comparison does not
  imply identical acceptance for arbitrary addresses. Transfer-hook
  execution and metadata updates are excluded.

For the two rate-limit workloads the ordinary Rootbit scan used 134,460
CU versus 300,295 for Anchor, and 171,848 versus 113,490 for Pinocchio.
Pinocchio unblocking used 996 CU versus 55,590 for the more restrictive
Rootbit model across eight transactions including failures. These totals reflect
different checks. No change to compiler defaults follows from them.

## Scope and observations

Use the [pinned Foundation tree](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4).
The Pinocchio update and closure adapt the signed Solana examples work
at `dc3bf6d`. The other layouts and expected states are modeled from the
corresponding original instructions. The [runner](transition.py) derives
the discriminators independently and binds each executable to the original
path, framework, topic, program ID, byte length and SHA-256 in the inventory.
Each pair shares a signed transaction. Initial accounts can differ between
trials with the same signed bytes. The [shared replay](extra.py) uses two
fresh LiteSVM banks per image. It checks every transaction account, all
fixture accounts, fees, error status, failing instruction, ordered inner
calls including account order, and repeatable CU. Any difference fails.

| Original and covered operations | Success | Rejection | Inner calls | CU saved by compact scan |
| --- | ---: | ---: | ---: | ---: |
| Native Favorites creation | 3 | 3 | 4 | 38 |
| Pinocchio Favorites creation | 3 | 3 | 4 | 38 |
| Native profile close | 2 | 6 | 0 | 50 |
| Pinocchio profile update and close | 6 | 9 | 0 | 114 |
| Anchor Hand with original Lever | 3 | 11 | 7 | 64 |
| Anchor transfer switch configuration | 3 | 9 | 0 | 158 |
| Anchor CreateAccount | 1 | 7 | 3 | 56 |
| Anchor fund rent vault | 3 | 7 | 6 | 74 |
| Anchor increment visits | 3 | 7 | 0 | 48 |
| Anchor set favorites | 3 | 8 | 0 | 80 |
| Anchor profile close | 2 | 10 | 0 | 48 |
| Anchor SOL by System CPI and direct transfer | 6 | 16 | 9 | 140 |
| Anchor SPL mint and transfer | 5 | 8 | 12 | 260 |
| Anchor rate-limit withdrawal | 7 | 15 | 19 | 316 |
| Pinocchio rate-limit withdrawal | 7 | 15 | 19 | 316 |
| Anchor AMM creation | 3 | 5 | 8 | 86 |
| Anchor airdrop root update | 3 | 10 | 0 | 94 |
| Anchor external address update | 3 | 5 | 0 | 38 |
| Anchor remove wallet | 3 | 7 | 0 | 110 |
| Pinocchio unblock wallet | 2 | 6 | 0 | 72 |

The last column isolates `compact_scan` on the same Rootbit sources.
Of 238 selected cases, 237 consumed fewer CU. Hand with a missing state
tied because it failed before scanning. Each of twenty Rootbit images
shrank by 16 bytes in local tests. Counts include rejections and repeated
messages across banks. Original image sizes may include other operations.
The comparison against original programs uses the ordinary scan. Log
contents, depleted budgets, account aliasing and other first-error
combinations are outside the comparison.

Closure uses exactly 62 bytes for Native (an Address with three 16-byte
strings), 49 for Pinocchio and 57 for Anchor (four empty strings). The
Native and Pinocchio close programs check ownership, authorization and
size without interpreting the retiring payload. The update program
accepts both the base and 61-byte Pinocchio layouts. These comparisons
exclude profile initialization, resizing, other Borsh layouts and
account re-funding within a transaction. Token creation, ATA creation,
other mint precisions, scaling overflow and Token-2022 are excluded.
The [Token-2022 suite](TOKEN22.md) has separate scopes and counts.

## Reproduction

Build the matching groups following the [Foundation instructions](README.md).
Use separate outputs for each group. The commands write
`foundation-transition.json` and `foundation-transition.md`.

```sh
python -B -m scale.foundation.transition --group core --inventory core/foundation.json --elf-dir elf --out core
python -B -m scale.foundation.transition --group anchor --inventory anchor/foundation.json --elf-dir elf --out anchor
python -B -m unittest discover -s tests -p 'test_foundation*transition*.py'
```

The unit tests use the Rootbit models alone and deliberately corrupt
the expected refund, suffix, CPI amount and placement, and program ID.
Original ELF comparisons require the inventory commands.
