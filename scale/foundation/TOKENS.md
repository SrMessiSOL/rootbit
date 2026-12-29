# Transfers through real token programs

The [replay](token.py) checks three subsets of the pinned Solana Foundation
examples. All accounts use local, synthetic keys. The same signed bytes run
against Rootbit and each original in separate LiteSVM banks.

## Promise and assumptions

- **OnlyIf**. Require distinct roles, canonical programs, an initialized
  classic token source and one signing owner. The native transfer requires
  an existing token destination. The Pinocchio transfer allows a missing
  destination and requires the recipient's associated address for the mint.
  The Token-2022 example assumes a mint and a source with CpiGuard.
  SPL checks the transfer authority, account state and balance.
- **Works**. With the specified roles, adequate compute and funding for
  fees and any creation, sufficient tokens and no active guard, a transfer
  must debit and credit the requested amount. The Token-2022 example
  transfers one unit at the mint's own precision.
- **Effect**. Compare complete modeled accounts including the mint and
  fee payer, first failing instruction, error, CPI order, stack height,
  program IDs, account indices resolved to keys and payload bytes.
  Creation spends rent once. Any later failure must undo its cost,
  creation and prior transfers, leaving only the transaction fee paid.

## Cases

| Upstream operation | Successes | Rejections | Recorded CPIs |
| --- | ---: | ---: | ---: |
| Native SPL transfer, selector 3 | 4 | 3 | 9 |
| Pinocchio SPL transfer, selector 2 | 6 | 9 | 52 |
| Pinocchio Token-2022 CPI guard, empty input | 3 | 4 | 9 |

The [native example](token_native.root) invokes SPL Transfer once. The
[Pinocchio example](token_pinocchio.root) first invokes CreateIdempotent.
Both include zero, a partial transfer, two consecutive transfers, a
quantity with its high bit set, insufficient funds, incorrect authority
and a late rejection.

The Pinocchio subset now includes the previously divergent missing
destination. This checks the six calls through ATA, System and SPL,
a second instruction reusing the new account, insufficient funds on
the first debit and rollback after a successful first debit. The model
derives rent from the bank for 165 bytes. Two trials use 1,729 lamports
per byte. The tests also compare a nonempty system-owned destination,
a truncated account, an uninitialized account and a wrong address.

The [CPI guard example](token_guard.root) uses TransferChecked and includes
a blocked CPI with error 42, insufficient funds with error 1, wrong
authority with error 4, mint precisions of 0, 6 and 9, and late rollback.

## Compiler decision

[Eligibility](../../rb/ata.py) depends on target IDs, exact permissions,
data and role identities. Only the canonical CreateIdempotent followed
by a terminal classic SPL Transfer into the same account can use this
rule. The quantity must be a u64 input. No aliases, deferred account
lists, earlier invocations, signer seeds or extension-capable targets
are admitted by this rule.

A destination declared `mut token` still passes fixed 165-byte layout,
owner and initialization checks before either call. A plain `mut`
destination has no declared fields or fixed size. The associated token
program can initialize it. After success, compare its updated account
header to the still-live SolAccountInfo length, require 165 bytes and
check the classic SPL owner. Build the next call using the saved account
bases and current length. Rootbit never reads a payload field through
the opaque destination. The pinned programs check address, mint, wallet
and token state. These conclusions assume the canonical programs and
Solana's account serialization and update rules.

The [regressions](../../tests/test_foundation_token_ata.py) include a
separate capped grant program. It places the resizable account before
the source and signer and uses a different instruction selector and
policy. Tests exercise an allowed grant and a rejection before CPI.

## Limits and policy differences

Three signed policy cases deliberately repeat a key for the destination
and the source, fee payer or recipient. Rootbit returns custom error 2
before invoking ATA. The original reaches ATA and returns InvalidSeeds.
Both preserve all modeled accounts apart from the fee. The report keeps
these three differences outside the 29 matching transactions. Other
aliases, malformed source accounts, logs, multisig, additional extensions
and arbitrary CPI privileges are outside the measured subsets.

## Replay

With the [Foundation build](README.md) under ../elf, run from the
compiler checkout with the pinned LiteSVM dependencies.

~~~sh
python -B -c "from pathlib import Path; from scale.foundation.token import run, policy_cases; p = Path('../elf'); print(run(p), policy_cases(p))"
python -B -m unittest discover -s tests -p 'test_foundation_token*.py'
~~~

Passing no ELF directory to `run` runs Rootbit and the model only.
Passing a directory requires all three binaries by default.
`policy_cases` always requires the original Pinocchio ELF. Logging,
dispatch and instruction coverage differ across these executables.
Sizes and CU describe these trials only.
