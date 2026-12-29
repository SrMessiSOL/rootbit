# Multi-CPI and Transfer Hook experiments

195 independent LiteSVM transactions, including 104 expected failures. This suite replays earlier cases. Do not add its size to earlier suite totals.

## CU / signed transaction bytes

Each cell includes all top-level instructions and nested calls. A dash means unmeasured. Rootbit split and chained use different programs compiled by the same compiler. The compiler admits additional fixed-layout sequences. The examples opt in by grouping the calls explicitly.

| Path | Rootbit split | Rootbit candidate | Pinocchio | Anchor |
|---|---:|---:|---:|---:|
| default_account_state | 8455 / 493 | 8223 / 479 | 8418 / 465 | - |
| interest_bearing | 8818 / 493 | 8585 / 479 | 8664 / 465 | - |
| mint_close_authority | 6299 / 518 | 6182 / 511 | 6269 / 466 | - |
| multiple | 8442 / 525 | 8214 / 511 | 8292 / 466 | - |
| non_transferable | 6168 / 486 | 6051 / 479 | 6126 / 465 | - |
| permanent_delegate | 6213 / 518 | 6098 / 511 | 6181 / 466 | - |
| transfer_fee | 9053 / 509 | 8820 / 487 | 9077 / 465 | - |
| refund | 13715 / 473 | 10446 / 457 | 7213 / 432 | - |
| immutable_owner | - | 5831 / 511 | 5739 / 464 | 9903 / 470 |
| memo_transfer | - | 6206 / 511 | 6104 / 463 | 10451 / 470 |
| pointer | - | 33835 / 593 | - | - |
| hello-world | - | 15634 / 345 | - | 18596 / 345 |
| counter | - | 17351 / 378 | - | 21005 / 378 |
| account-data-as-seed | - | 17469 / 378 | - | 21131 / 378 |
| transfer-switch | - | 17184 / 378 | - | 19577 / 378 |
| block-list | - | 34668 / 411 | 22485 / 411 | - |
| transfer-cost | - | 66216 / 576 | - | 71047 / 576 |
| allow-block-list | - | 22966 / 411 | - | 19915 / 411 |

## ELF bytes

| Path | Split | Candidate | Pinocchio |
|---|---:|---:|---:|
| Seven mint routes | 13648 | 15008 | 17320 |
| Escrow refund | 8920 | 6800 | 19864 |

## Interpretation

* The seven mint paths compare full mint bytes, rent and owner at two and six decimals. Rootbit allocates then performs setup in two instructions total. Pinocchio uses one. Rootbit accepts an externally calculated fee cap and separate role keys. The reference computes the cap itself. The bundles expose different operations.
* Refund groups TransferChecked and CloseAccount. Retiring the offer still requires a second instruction. The close_denied fixture verifies an actual successful SPL transfer followed by a failed close and complete rollback. The rollback fixture additionally fails the final offer instruction.
* Immutable Owner and Memo Transfer cover account setup only. The NFT pointer fixture creates a zero-decimal mint, a self-referencing pointer and an ATA, mints one unit and revokes mint authority. Repeating issuance fails atomically. No metadata content, game or master edition is created. No reference timing is claimed.
* Hooks use real Token-2022 transfers with preloaded metadata lists. Rootbit currently accepts specific TLV layouts, owner transfers and selected policy modes. The allow/block case uses a single AB metadata field with empty name, symbol and URI. Mixed thresholds and admin setup remain open. The block-list case uses both wallet records and ImmutableOwner. Rootbit checks additional PDAs.
* Hello, counter, account-data seed and switch also reject direct calls outside a transfer. Both counter examples log 8 starting from 7 and leave the account unchanged, matching the pinned implementations. Rootbit emits numeric logs. Switch-off and blocked-wallet cases preserve pre-state.
* Transfer cost uses a synthetic wrapped SOL account and a 60-unit delegated allowance. Tests cover 1, 51, 60 and 61 units, including rollback on insufficient allowance. The counter remains unchanged. No network or wallet is involved.
* CU depends on chosen addresses, program logs and checks. The state fixtures do not establish full ABI equivalence. See cpi-results.json for per-case CU, signed bytes, instruction counts, ELF sizes, hashes, errors and logs.

## Reproduce

Use the exact setup in README.md, including the pinned examples checkout and Cargo locks. Build the Tokens and Token-2022 reference projects first. Then run from this directory.

    python build.py tokens/token-2022/transfer-hook/
    python multi_cpi.py
