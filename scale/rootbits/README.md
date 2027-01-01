# Rootbits paid mint

Can one buyer get 1, 2, 4 or 8 unrevealed Core assets in a single signed transaction? How much compute, account funding and fee does each implementation need? A purchase succeeds only inside the wallet and collection limits, during an open sale and with sufficient ROOTBIT. Success moves exactly the price into the treasury, updates both limits and mints the requested assets to the payer. Rejection must revert every change in the failed transaction except its fee.

## Scope

| Label | Code executed |
| --- | --- |
| full | [Mainnet program snapshot](programs/README.md), all six Rootbit routes |
| rootbit | Only the three purchase routes, rebuilt via `rb.dispatch.bundle` with unmodified `rb.build_profile.DISPATCH` |
| native | Rust sBPF port with explicit account validation and the same three routes |
| anchor | Anchor 1.2.2 account validation with `#[derive(Accounts)]` and `try_accounts`, a one-byte router and the same Rust business logic and CPIs |
| candy | [Core Candy Guard and Machine](programs/CANDY.md), sequential ConfigLineSettings for identical names and two-character URI suffixes |
| hidden | Additional Candy Machine control with HiddenSettings and decimal URI suffixes |

The compiler revision is [9d1caca](https://github.com/SrMessiSOL/rootbit/tree/9d1caca8c5b6dab9183741f267bab4fc4ea2abd5). The benchmark changes no compiler flags. Native and Anchor use the same pinned platform-tools, SDK lock and release settings. Anchor uses the project's wire format instead of its usual eight-byte selectors. These are specific implementations. The measurements do not establish a universal compiler ranking.

## What is held fixed

- Same price of 100,000 ROOTBIT per asset (six decimals), Token-2022 mint, treasury ATA, Core collection, royalty plugin, owner, 1,024 supply and eight per wallet. New wallets start with exactly the purchase amount, existing token accounts and a fresh counter. The two Core collection counters start at zero for cost measurements.
- Identical fee payer and asset signers by sample, five deterministic buyers per size. A separate boundary case ends at both caps. Four rejections cover a one-unit shortfall, wallet cap exceeded by one, a paused sale and supply short by one. The last case checks how many Core calls executed before rollback. Five samples vary PDA bumps. They do not measure network latency.
- The four custom runs use identical signed packets and a single aggregate TransferChecked. The comparator checks complete recorded CPI order, depth, addresses and data, fees, errors and post-state digests. Each successful asset is checked byte for byte and the entire collection including royalties is checked after each purchase.
- Core Candy Guard uses MintLimit, Token2022Payment and StartDate. A future start models the paused condition. Its native flow charges once per asset. It uses a two-byte counter and a Core UpdateDelegate, growing the collection from 272 to 319 bytes. Its supply counter and the collection start synchronized. Exact sequential lines use a 6,929-byte machine account. The 652-byte hidden control emits #00 through #07 on the fresh purchases. Guard management, reveal and setup are outside this benchmark.
- Every run uses disposable LiteSVM banks, verified signatures, real Core and Token-2022 binaries, a rent parameter of 2,575 and no priority fee. Sale state, counters and lookup tables are provisioned in memory. No wallet, RPC endpoint, deployment or on-chain transaction is used by CI.

## Packets and costs

Signed v0 packets up to four items use an 800,000 CU limit. Eight uses a shared address lookup table and the default budget. If a packet exceeds 1,232 bytes the harness also measures it with every eligible non-signer in a table and no budget instruction. Oversized packets never reach the bank. The lower bound applies to this direct instruction layout. An alternative wrapper program would be a separate design.

When eight do not fit, the benchmark measures two consecutive four-item purchases on the same bank. A failure on item eight leaves the first four paid and minted. One purchase and two purchases have different atomicity. Costs for the split case include both transactions. The fee is separate from the lamports placed in the new assets and counter. CU savings alone do not lower the base signature fee.

## Reproduction

The [GitHub Actions workflow](../../.github/workflows/rootbits-mint.yml) uses pinned actions and hashed inputs. Re-run it on this experimental branch, or reproduce in an isolated fork using the same branch name. The final job prints the median, range, signed bytes, signatures, lamports, CPI counts and rejected transaction costs. Artifacts contain the JSON receipts, ELF binaries built by CI, tool versions, resolved Rust lockfile and Markdown report. The three purchase source hashes and the complete production payload hash are checked in the replay. The snapshots are described in [programs](programs/README.md).

The comparison covers these execution paths on the pinned runtime. It excludes setup and maintenance costs, contention, wallet UX, marketplace indexing, priority markets, live inclusion and verification of other program routes.
