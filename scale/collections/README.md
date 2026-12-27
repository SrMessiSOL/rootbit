# A fixed pool of public keys

## Contract before lowering

Each account has a 136-byte header followed by parallel arrays of owner
keys, balances, checkpoints and credits. A position is 56 bytes across
those arrays. Every operation must reject indices outside the configured
capacity. A new position must follow the last one, pass a duplicate scan
over just the earlier keys and increase the count once. The checkpoint
decides whether to set the owner or compare the stored key. Moving that
decision into the append branch would change the original contract.

Preserve the signed input, first error, rollback, Token-2022 transfers,
fees and every byte of mutable accounts. Read the clock from the same
sysvar. Compare a new position and an existing one, a repeated owner,
a different signer, the last position, a failed CPI after earlier writes,
pause and withdrawal, a reward after exit and a repeated claim.

Use a bounded scan over `pool.owners[j]` and address the selected
`pool.owners[idx]` directly. Keep the same pool capacity and public
wire format. The reference expands these tests into explicit branches.
The indexed and expanded versions must have the same observable effects.
Measure both in fresh LiteSVM banks, separating accepted and rejected
costs. Smaller capacities measure code scaling only. All lifecycle
comparisons use 32 positions.

This is a compiler workload with synthetic preloaded accounts. It does
not provision vaults, establish production suitability, demonstrate
whole-program verification or estimate network fees. It must never be
funded. The original staking pilot used the compact error profile, which
can map distinct failures to the same code.

## Reproduce

Use Python 3.13 and the pinned solders 0.29.0 environment from the
compiler tests. From the repository root run

```sh
python -B -m scale.collections.benchmark
python -B -m unittest discover -s tests -p test_staking_collection.py
```

The [compact source](staking.root) uses a counted loop. The
[builder](benchmark.py) reconstructs the old source and checks its ELF
against the digest of the PR #85 build in the tests and replay. Both
profiles use compact errors. The indexed profile enables native loops.
A separate test also replays Beta with full error codes on both sides.
The tests reject increased CU on any of the 100 compact-profile cases,
an ELF at or above 11,648 bytes, or a change in indexed size across
the five sampled capacities.

For a fresh Rust comparison, follow the [peer recipe](../matrix/PEERS.md)
through `rebuild-peers.sh` on a disposable Linux runner. Reuse its build
directory once per run.

```sh
bash scale/collections/rebuild.sh ../peer-build
python -B -m scale.collections.replay --rust ../peer-build/staking.so --out ../report
```

The [Rust source](rust/src/lib.rs) is the single-epoch pilot with
Pinocchio 0.9.2 and release overflow checks. The rebuild uses the
existing Anza v1.57 toolchain and a separate locked crate. The original
devnet control was built with v1.59. The report records whether a Rust
ELF reproduced that exact digest. To repeat the original comparison
locally, pass the trusted original `stake_rs.so` to `--rust` instead.
No archived CU values are substituted for a missing executable.

## What the replay establishes

Each of two phases sends 50 signed transactions to each ELF in separate
banks. The same pool, program ID, clock, signers and signed messages are
used within each comparison. The two PDA bumps are 255 and 254. Each
successful instruction determines the bank state for the next one. An
independent Python ledger checks all bytes of the pool and the three
writable token accounts at each step. The runner compares ordered CPI
instructions, payer fees and exact Rootbit errors. Both phases fill 32
positions with distinct signers, then exercise the first and last.

The compact indexed image measured 7,840 bytes at capacities 4, 8,
16, 24 and 32. The expanded control measured 9,336, 11,640, 16,248,
20,856 and 25,464 bytes respectively. Against the 32-position control,
94 transactions consumed fewer CU, six tied and none cost more.

| Beta, local LiteSVM | Expanded | Indexed | Original Rust control |
|---|---:|---:|---:|
| ELF bytes | 25,464 | 7,840 | 11,648 |
| Initialize CU | 968 | 968 | 5,419 |
| First stake CU | 4,078 | 3,593 | 8,445 |
| Stake at slot 31 CU | 4,177 | 3,721 | 9,685 |
| Partial withdrawal CU | 3,998 | 3,570 | 8,328 |
| Claim after exit CU | 4,004 | 3,574 | 8,273 |
| Pause CU | 969 | 967 | 5,303 |

Initialization excludes system account creation. The new ELF ran
locally only. The original binaries yielded 78 successful transactions
and 22 rejections apiece. Rust returned `InvalidArgument` instead of
Rootbit's compact `Custom(1)` on 20 rejected preconditions. The two
other rejections were failed token transfers and included CPI rollback.
See `staking.json` for every case, including errors and digests.

These fixtures use a valid, empty initial pool and 165-byte token
accounts. Rust binds the owner on append. Rootbit uses an empty
checkpoint. The tests do not establish equivalence for arbitrary
preloaded state, all mint extensions, every possible public-key prefix,
epoch boundaries or all execution budgets. Duplicate scanning still
depends on the number of earlier positions.
