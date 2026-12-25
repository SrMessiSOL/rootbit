# Runtime replay 001

Two separate comparisons. No three-way equivalence claim.

## Rust counter vs Rootbit

We compiled the checked-in counter with rustc and executed its translation in LiteSVM. Across 515 deterministic inputs, 125 returned Some with matching account bytes and 390 returned None with Rootbit custom error 1 and unchanged state. The first case overflows the second addition after the first succeeds. Native Rust has no Solana error code here. We model None as rejection without committing any state.

## Anchor Puppet vs Rootbit set_data

We sent signed transactions to separate LiteSVM instances with the same program address, instruction bytes and starting state. We read the full target account back after each transaction, including failures. Fee payer changes are excluded. The Anchor binary is an external fixture. The local fragment represents its assignment and uses a placeholder address.

All 516 ordinary writes matched the expected account in both Rootbit modes. Seven additional cases exposed differences.

| Case | Anchor | Rootbit default | Rootbit with --trailing |
| --- | --- | --- | --- |
| Short input | 102 | 1 | 1 |
| Read-only account | 2000 | 1 | 1 |
| Wrong owner | 3007 | 1 | 1 |
| Wrong account discriminator | 3002 | 1 | 1 |
| Wrong instruction discriminator | 101 | 1 | 1 |
| Extra instruction byte | write | 1 | write |
| Extra account byte | write, preserve suffix | 1 | write, preserve suffix |

Numbers are custom instruction errors. Every rejection left the target unchanged. The opt-in mode matched acceptance and final account state in 523/523 cases. Exact error and state agreement was 518/523. Clients that branch on Anchor errors can observe the difference.

The regression test records these known differences explicitly. A passing run means the observations held. It does not certify compatibility. Only enable trailing bytes after checking the original program's behavior.

## Replay 002: error priority and composition

Generate the opt-in profile with `python anchor_assignment.py assignment.rs assignment.json set_data --anchor8`. The compiler accepts abi anchor8 for one owned writable account, two eight-byte discriminators and no initializer. Earlier modes retain their behavior.

516 ordinary writes matched. A separate 256-case matrix (8 payloads x 8 layouts x 2 owners x 2 writable settings) matched exact errors and final state for 252 failures and 4 writes. Some cases overlap earlier replays. Observed priority:

1. Missing discriminator (100), unknown instruction (101), incomplete argument (102).
2. Wrong owner (3007).
3. Short account discriminator (3001), wrong discriminator (3002), incomplete data (3003).
4. Missing writable permission (2000).

Missing or extra accounts, uninitialized accounts, other handlers and custom constraints need separate evidence. This mode is outside the fixed-ABI proof model.

### Multiple accounts, CPI and PDA

The manually ported pull_strings caller pins the callee address and forwards a writable account. Four values matched across Anchor to Anchor, Rootbit to Anchor and Rootbit to Rootbit. Six rejection scenarios preserved state. Three read-only cases returned 1 in the migrated caller before CPI, while Anchor returned 2000, 3007 or 3002. The remaining three codes matched.

Signer initialization uses a payer, state account and System Program. With starting balances of 0, 900000 and 2000000 lamports, created accounts and payer balances matched. Reinitialization preserved state but returned custom error 0 in Anchor and 1 in Rootbit.

The PDA variant exercises the same funding levels, incorrect addresses and retries in Rootbit only. No equivalent Anchor PDA fixture is included. These are manual ports.

## Run all checks

From experiments/migration with Python 3.13, rustc and Cargo 1.95 tested on Windows:

```sh
python -m pip install solders==0.29.0
git clone https://github.com/kevinheavey/anchor-bankrun.git
git -C anchor-bankrun checkout 22ec980f0e462b95a22ce874cdc579f84328772d
python run_all.py anchor-bankrun/tests/anchor-example/target/deploy
```

The runner builds the bundled experimental compiler offline into a temporary directory and checks both external fixture digests. Transactions run locally. A passing run includes assertions for known differences.
