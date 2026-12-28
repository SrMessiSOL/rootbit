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
| Native profile close | 2 | 6 | 0 | 50 |
| Pinocchio profile update and close | 6 | 9 | 0 | 114 |
| Anchor profile close | 2 | 10 | 0 | 48 |
| Anchor SOL by System CPI and direct transfer | 6 | 16 | 9 | 140 |
| Anchor SPL mint and transfer | 5 | 8 | 12 | 260 |

The last column isolates `compact_scan` on the same Rootbit sources.
All 70 selected cases consumed fewer CU and each of five Rootbit images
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
python -B -m unittest discover -s tests -p test_foundation_transition.py
```

The unit tests use the Rootbit models alone and deliberately corrupt
the expected refund, suffix, CPI amount and placement, and program ID.
Original ELF comparisons require the inventory commands.
