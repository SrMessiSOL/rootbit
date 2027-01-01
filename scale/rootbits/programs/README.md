# Rootbits mint fixtures

The benchmark loads these files into disposable LiteSVM banks in GitHub Actions. The public Solana mainnet-beta snapshots were collected at different slots. They provide pinned inputs for a controlled comparison. The combined state is synthetic.

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `core.so` | 848320 | `51d41542456639a01820c747e72b9d3b4ca258930a5bbb7e78db0cda133dc209` |
| `token.so` | 1382016 | `15a2e615a42e20f31714bbaaee43002ae6f1cda2e8d7118243117ab3c1342e2d` |
| `mint.bin` | 387 | `4d31a134ef2012e2cbc2443d7f7b9aa71ebdd7ebf72315f77190fd1efc26c709` |
| `collection.bin` | 272 | `6ab468957767c5c86e72439366afb04ca6e7dad6d010b96cd9ca8078bf494231` |
| `rootbits.so` | 37224 | `63e0568babc5829231aa70c9804a297a25cf3f7a4061ccdc0d04dc92779bd36d` |

## Shared programs and account data

The snapshot at slot 488481979 includes the following three files.

- `core.so` is Metaplex Core, program `CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d`. Its ProgramData address is `9ZC25KLUrfgSoFVgjE1rrydZBbZns58UXi8A8ZhTdGfr`. The recorded upgrade slot is 455005931. See [LICENSE.core](LICENSE.core).
- `token.so` is SPL Token-2022, program `TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`. Its ProgramData address is `DoU57AYuPFu2QU514RktNPG22QhApEjnKxnBcu4BHDTY`. The recorded upgrade slot is 460497271. See [LICENSE.token](LICENSE.token).
- `mint.bin` contains the account data of the ROOTBIT payment mint `EPtvcFkQw2pU3U8xG9yvQ88NJQwEwAj2zN5YB8e2KRby`, owned by Token-2022.

The finalized snapshot at slot 488753315 supplies `collection.bin`, the account data of the Metaplex Core collection `E5mhbDU9CnGNua7DNqWbiSnzek47nqymjiNYk3GEiEnU`.

The shared program images contain the ProgramData payload after the 45-byte upgradeable loader header. The two account data files contain the entire decoded data field. The hashes above identify the original bytes before any in-memory fixture setup. Later on-chain reads can differ after a program upgrade, a mint or an account update.

## Rootbits and Candy Machine

`rootbits.so` comes from the local production release for program `DkrgwnoijggWG6377VpJQeifdZ1YnT8RtXpXJ3VJRe5V`. It was built with the unified `experimental` profile of [Rootbit at 9d1caca](https://github.com/SrMessiSOL/rootbit/tree/9d1caca8c5b6dab9183741f267bab4fc4ea2abd5). Its size covers all six routes, including mint, reveal, payment, administration, draw and counter initialization. Keep this distinction when comparing sizes with implementations limited to the purchase path.

At finalized slot 488755261 the public ProgramData account `uptGx1HWEPcCkKXCQBktxkgTAmkxjCokZAZ5ybAswHx` had 37,269 bytes. Its last deployment slot was 488715552. The SHA-256 of its entire payload after the 45-byte loader header matched the release image above. This observation fixes the deployed reference at that slot.

See [CANDY.md](CANDY.md) for the separate Core Candy Machine and Candy Guard images, account addresses, slots, hashes and license.
