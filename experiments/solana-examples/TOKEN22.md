# Token-2022

109 LiteSVM transactions across nine topics, including 61 expected rejections. The mint fixtures compare full bytes, owner and rent including extension records. Supply, token balances and rollback are checked where applicable.

Each cell lists total CU / signed transaction bytes. The fee payer and signers are included. A dash means no aligned case was measured.

| Path | Rootbit | Anchor | Pinocchio | Rust |
|---|---:|---:|---:|---:|
| default_account_state success | 8455 / 493 | 14693 / 453 | 8418 / 465 | 12640 / 465 |
| interest_bearing success | 8818 / 493 | 40729 / 456 | 8664 / 465 | - |
| mint_close_authority success | 6299 / 518 | - | 6269 / 466 | 10078 / 466 |
| multiple success | 8442 / 525 | - | 8292 / 466 | 12646 / 466 |
| non_transferable success | 6168 / 486 | 9471 / 437 | 6126 / 465 | 9835 / 465 |
| permanent_delegate success | 6213 / 518 | - | 6181 / 466 | - |
| transfer_fee success | 9053 / 509 | - | 9077 / 465 | 13557 / 465 |
| issue_interface success | 2426 / 373 | 6267 / 381 | - | - |
| guard disabled | 4707 / 406 | 10186 / 439 | 3569 / 398 | - |
| guard enabled | 4725 / 406 | 9835 / 439 | 3475 / 398 | - |

## Scope

* Seven mint workflows use two decimals and the same payer as freeze and mint authority. Cases at six decimals are included for the variable-decimal references. Rootbit uses three or four instructions in one atomic transaction, Pinocchio and native use one. Anchor uses two for the default state and interest updates. The Anchor close and delegate examples omit freeze authority and are excluded from these comparisons.
* The fee cap is five whole tokens converted by the Rootbit client. The reference programs compute the cap on chain. The schedule changes from 100 to 1000 basis points. Mint setup does not measure subsequent fee collection.
* CPI Guard uses a preloaded extension and an existing recipient PDA. All three enabled cases require Token-2022 error 42 and unchanged balances. The disabled cases transfer one base unit. Account constraints and logging differ. The basics fixture tests minting only.
* ELF sizes include all instructions in each program. The eleven-route Rootbit bundle and references expose different APIs. See extension-results.json and interface-results.json for hashes, sizes, per-case results and logs.

## Escrow profile (classic SPL)

Transfer 6018 CU, close vault 4410 CU, retire offer 3287 CU. All three instructions validate the offer and vault addresses. These totals include nested CPIs and cannot isolate PDA cost. Pinocchio uses a single instruction. No validation was removed.

## Reproduction

Use the pinned checkout and toolchain in README.md. Run the following commands from this directory. The escrow profile reads the separate refund-results.json fixture.

    python build.py tokens/token-2022/basics/ tokens/token-2022/cpi-guard/ tokens/token-2022/extensions/
    python build.py tokens/token-2022/transfer-hook/hello-world/ tokens/token-2022/transfer-hook/counter/
    python token22.py

## Reference-only transfer hooks

These six Anchor runs are excluded from Rootbit coverage. Token-2022 calls the hooks from TransferChecked at amounts 1, 50 and 51. The counter logs 8 while the serialized counter remains 7 in each independent fixture. The transfer above 50 succeeds with a warning. See hook-results.json.

    python build.py tokens/token-2022/transfer-hook/hello-world/ tokens/token-2022/transfer-hook/counter/
    python hook_reference.py
