# Rent vault debit

This subset covers `CreateNewAccount` only. The [native program](https://github.com/solana-foundation/program-examples/blob/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/pda-rent-payer/native/program/src/instructions/create_new_account.rs)
takes one byte, tag 1, and searches for the canonical `rent_vault` PDA.
The [Pinocchio program](https://github.com/solana-foundation/program-examples/blob/dbda10716155e8a00ca2023d8660c32035bf17c4/basics/pda-rent-payer/pinocchio/program/src/instructions/create_new_account.rs)
takes tag 1 followed by a supplied bump. Both transfer lamports directly.
There is no allocation CPI and no data write.

- **OnlyIf**. Require the writable destination, the writable program-owned
  vault with the expected PDA and a third role, normally System. The example
  clients sign for the destination. The handlers also accept an unsigned
  destination and ignore the third key. Separate cases exercise both.
- **Works**. Given adequate funding, the debit equals the bank's current
  minimum for zero data bytes. With the same signed transaction and initial
  balances, changing the rate from 6,960 to 1,729 changes the debit from
  890,880 to 221,312 lamports. The tests use a unit exemption multiplier.
- **Effect**. Credit the destination, debit the vault and charge only the
  transaction fee to the separate fee payer. A fully depleted vault disappears.
  The runner checks every account in the signed message and zero inner
  instructions. It checks rollback on a missing third role, including a
  failure after a successful debit, and on insufficient remaining rent.
  The bank rent error identifies the vault by account index.

The [runner](vault.py) checks 10 native and 11 Pinocchio cases. Pinocchio
also accepts a second valid bump. The 21 comparisons use 13 distinct
transactions. Fifteen succeed and six reject. For a fresh destination the
[CI build at 7d6f4d9](https://github.com/SrMessiSOL/rootbit/actions/runs/52207582670/job/161443571509)
used 1,776 CU for Rootbit and 2,659 for native. The explicit-bump Rootbit
and Pinocchio pair used 1,781 and 1,748 CU. The same Rootbit images against
different local native and Pinocchio binaries gave 2,861 and 1,780 CU for
those references. Compare results within one build.

## Separate policy observations

`policy_cases` checks rollback and fees on eleven rejections.
Both variants differ on a mismatched PDA, wrong owner, each read-only
role and insufficient balance. The `seeds.vault` mapping now agrees with
Pinocchio on `InvalidSeeds` for a non-derivable bump. This is distinct
from comparing a valid derivation with a different key.
These cases stay outside the matched CU
counts. Vault initialization, other instruction lengths, aliases,
arbitrary data layouts, logs and compute exhaustion are out of scope.

Run `python -B -m unittest discover -s tests -p test_foundation_vault.py`
for local checks. The [paired runner](PAIRS.md) requires the two
`basics/pda-rent-payer/{native,pinocchio}/program.so` images for
differential evidence.
