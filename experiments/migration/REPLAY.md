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

## Run

From experiments/migration, inspect the optional translation with Python alone.

```sh
python anchor_assignment.py assignment.rs assignment.json set_data --trailing
```

The full replay additionally needs rustc (tested 1.95.0), Python (tested 3.13), solders 0.29.0, and the experimental rootbit-next executable. This executable is not bundled in this PR. The stable CLI cannot be assumed to work. The replay is therefore only independently runnable by developers with that experimental build.

```sh
python -m pip install solders==0.29.0
git clone https://github.com/kevinheavey/anchor-bankrun.git
git -C anchor-bankrun checkout 22ec980f0e462b95a22ce874cdc579f84328772d
python replay.py /path/to/rootbit-next anchor-bankrun/tests/anchor-example/target/deploy/puppet.so
```

The script checks the Anchor binary digest before loading it. No RPC or funded wallet is required. Next, test error precedence with multiple simultaneous invalid conditions before designing error mapping.
