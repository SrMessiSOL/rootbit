# Tokens on LiteSVM

131 transaction runs including 66 expected rejections. Selected paths across nine topics. No complete NFT lifecycle or claim proof is measured.

## Successful transactions

Each cell gives transaction CU / stripped program bytes. A dash means unmeasured. Bundled code is counted in full. ELF sizes include different operations across programs and cannot establish language-level size rankings.

| Operation | Rootbit | Anchor | Pinocchio | Native Rust |
|---|---:|---:|---:|---:|
| create success | 2676 / 11528 | - | 3039 / 11560 | - |
| authority success | 2873 / 11528 | - | 2944 / 30000 | 4792 / 89656 |
| mint_one success | 2900 / 11528 | - | - | - |
| issue success | 1360 / 11528 | 21306 / 206768 | 7254 / 11560 | 11221 / 107512 |
| issue cold | 16378 / 11528 | 42770 / 206768 | 17738 / 11560 | 31081 / 107512 |
| issue idempotent | 5796 / 11528 | 21306 / 206768 | 7254 / 11560 | 11221 / 107512 |
| transfer success | 1359 / 11528 | 30522 / 206768 | 7225 / 11560 | 31219 / 107512 |
| transfer cold | 14884 / 11528 | 47500 / 206768 | 16313 / 11560 | 48257 / 107512 |
| transfer idempotent | 5796 / 11528 | 30522 / 206768 | 7225 / 11560 | 31219 / 107512 |
| refund success | 13715 / 8920 | 13745 / 210936 | 7213 / 19864 | 11110 / 109848 |
| admin_mint success | 8928 / 3008 | 27485 / 302064 | - | - |
| admin_mint cold | 22349 / 3008 | 44350 / 302064 | - | - |
| amm success | 2853 / 2416 | 6450 / 289936 | - | - |
| amend success | 1677 / 2144 | 4129 / 267264 | - | - |
| delegate success | 2782 / 2480 | 7211 / 158040 | - | - |
| fundraiser success | 18162 / 4968 | 25949 / 212800 | - | - |

## What the rows measure

* create allocates and initializes a classic mint. Rootbit uses two atomic instructions. Pinocchio allows a separate signing payer and an unsigned mint authority.
* issue and transfer use 42 whole tokens at six decimals. Anchor accepts whole units. Rootbit accepts atomic amounts. The success row assumes an existing destination, with Rootbit checking mint and owner only. The idempotent row adds an ATA instruction for Rootbit and repeats the original reference calls. The cold row includes creation and checks rent, fees and balances. For cold issue the fee payer receives the tokens because native creates its own ATA. PDA derivation cost varies with the addresses.
* authority creates a mint authority PDA. admin_mint uses a self-authorized mint, an admin config, nine decimals and an existing or newly created ATA. mint_one only issues one zero-decimal unit. No Metaplex metadata, master edition or enforced uniqueness.
* refund releases escrow, closes the vault and retires the offer. Rootbit uses three instructions in a single transaction. It also tests rollback on the third instruction. Offer creation and exchange remain open.
* amm creates the configuration only. amend replaces a tree root before claims. delegate performs an authority transfer only. Swaps, proof-based claims and external signature flows remain open.
* fundraiser initializes a campaign and an empty vault in one transaction. Rootbit creates the ATA first. Threshold cases use 3 raised to mint decimals at 0, 6 and 9. Contributions and withdrawals remain open.

Existing implementations differ in logging, account constraints, transaction structure and instruction encoding. State assertions cover the selected fixtures. A matching rejection means the expected acceptance status and state effects, not identical error codes across languages.

## Compiler regression check

38 Rootbit fixtures compared to compiler 748bfb0 with unchanged outcomes and no CU or ELF increases. pda-baseline.json stores suite, operation, case, CU, bytes and error. The baseline predates cold and idempotent rows.

## Reproduce

Use the pinned checkout and tools from README.md. Build the following catalog prefixes with python build.py, then run python basics.py and python tokens.py from this directory. The JSON files retain ELF hashes, transaction logs and errors.

    tokens/token-metadata/anchor
    tokens/token-metadata/pinocchio
    tokens/token-metadata/native
    tokens/transfer-tokens/anchor
    tokens/transfer-tokens/pinocchio
    tokens/transfer-tokens/native
    tokens/escrow/anchor
    tokens/escrow/pinocchio
    tokens/escrow/native
    tokens/token-fundraiser/anchor
    tokens/merkle-tree-token-claimer/anchor
    tokens/token-swap/anchor
    tokens/external-delegate-token-master/anchor
