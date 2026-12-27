# Indexed staking on Solana devnet

The [public receipts](staking-devnet.json) cover four new pools on
devnet, two for each implementation. Each uses a distinct six-decimal
test mint under Token-2022 and plain token accounts. No real assets.
Do not send funds. Rootbit uses a fresh program account. Rust reuses
the original Pinocchio v1.59 toolchain build. The actual ELF hashes and
ProgramData addresses were read back at finalized slot 537549487.

| Full transaction | Rootbit Alpha | Rust Alpha | Rootbit Beta | Rust Beta |
|---|---:|---:|---:|---:|
| ELF bytes | 7,840 | 11,648 | 7,840 | 11,648 |
| Pool creation and initialization CU | 794 | 4,068 | 1,118 | 5,569 |
| First stake CU | 3,265 | 6,947 | 3,593 | 8,445 |
| Pause CU | 645 | 3,803 | 967 | 5,303 |
| Partial withdrawal CU | 3,242 | 6,830 | 3,570 | 8,328 |
| Withdrawal of remainder CU | 3,242 | 6,830 | 3,570 | 8,328 |
| Claim after exit CU | 3,246 | 6,775 | 3,574 | 8,273 |

Each column has one observation per action. Alpha uses PDA bump 255,
Beta uses 254. The 28 finalized transactions include four mint setups.
There are also five rejected RPC simulations per pool. Only landed
transactions have signatures. The runner checked principal, rewards
and the remainder after claiming. Pool identities and elapsed time
differ. Compare the [Rootbit stake](https://explorer.solana.com/tx/228vUCtMHr5hZ57MS1FT6QrcEh42dexXHjWw1LMDtka1azd7Jr5VGA1CgrSwCDC6DyHFAj6YP1DdSS7tZCKkCYUm?cluster=devnet)
and the [Rust stake](https://explorer.solana.com/tx/5JB3pW9nKNtyJ1H2xirJiPBmTkXuuuMeob4AQn2Xe32B5T9M81s5hRTD3ijULJzXZCA2rDe6hNHzXGuapeULvhda?cluster=devnet).

Rebuild with `python -B -m scale.collections.benchmark` from the repository
root. Compare the 32-entry digest to the recorded Rootbit digest. For
each recorded signature, retrieve the finalized transaction from devnet
and check program, pool, fee, CU and success. Program accounts remain
upgradeable. Historical evidence does not establish their current bytes.
The [offline tests](README.md) separately fill all 32 positions, check
rollback and compare rejection codes. Extensions, public custody, mint
selection and recovery of unused rewards remain outside this pilot.

## Linked memory regression

The [second set of receipts](linked-devnet.json) covers four new pools,
28 finalized transactions and 20 rejected simulations. Both deployed
programs matched the local ELFs byte for byte before and after the run
(slots 537557383 and 537557935). All CU results above repeated exactly.
The deployment signature refers to the original deployment. Only the pool
transactions are new. This program uses the standalone key scan. The
[checked dispatch experiment](../LINKED_KEYS.md) runs separately in LiteSVM.
