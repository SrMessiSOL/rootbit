# Single-byte stores against Pinocchio

Compare the same checked account updates before and after enabling
`byte_stores`. Keep every other compact profile flag fixed. No RPC or funded
key is needed. Never fund these deterministic local accounts.

## Contract and scope

One writable, program-owned account per instruction. Decode all integers
little endian. Tag 3 adds a u64 delta to the distance at offset 8 of a
16-byte record after an 8-byte header. Tag 7 writes the last byte of a
17-byte record after a 1-byte header. Both take a u64 index.

The first error and its instruction, fees, absence of CPIs, both complete
accounts and rollback of preceding changes must match the independent model.
Reject an out-of-range slot before arithmetic and a u64 overflow before
business rules. Version 1 rejects delta 17 and state 0. Version 2 additionally
rejects delta 18 and state 1. Exactly four signed cases at each capacity
must change outcome, including two second-instruction rollbacks.

Each profile runs 36 transactions at capacities 2 and 4096 for both
policies. The 144 observations include 36 successes and 108 rejections,
with repeated messages across states and policies. Totals are unweighted
fixture sums. Only Rootbit gets the separate linked member checks. They
cover write locations under the checker's assumptions, not complete
admission or rejection semantics. Do not infer production traffic, total
program correctness, engineering time or general language superiority.

## Reproduction

Use a clean checkout, Python 3.13 and the project's pinned solders 0.29.0
and z3-solver 4.13.4.0 environments. Extract [platform-tools v1.59](https://github.com/anza-xyz/platform-tools/releases/tag/v1.59)
into TOOLS. Pinocchio 0.12.0 is locked. The optional fetch prepares an empty
Cargo cache. Run from the repository root with a new output path outside Git.

~~~sh
"$TOOLS/rust/bin/cargo" fetch --locked --target sbpfv3-solana-solana --manifest-path scale/matrix/record_bytes/rust/Cargo.toml
python -B -m scale.matrix.record_bytes.run --tools "$TOOLS" --out ../records.json
~~~

The build runs offline. The three Rust profiles use opt-level 3, z, and
3 with an entrypoint limit of two accounts (one permitted and the first
excess account). All keep release overflow checks, fat LTO and one codegen
unit. The latter limit is specific to this ABI. To reuse previously built
images, substitute `--images DIR` for `--tools "$TOOLS"`. The directory must
contain the twelve stripped files `rust-{capacity}-{version}-{3|z|limit2}.so`.
The program checks all reference hashes before VM use. The report records
compiler revision and local edits, input messages, source and ELF hashes,
options, executable segment sizes, per-case costs and paired regressions.
The controls come from Rootbit `12b8933e846688a25189edd5f2a8d57095d47cb8`
and the pinned build above. Revisit the pins explicitly after compiler changes.

## Results against the pinned controls

| Profile | Accepted CU (36) | Rejected CU (108) | Total CU | ELF bytes | Executable segment bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rootbit compact | 8,472 | 5,854 | 14,326 | 1,664 | 1,544 |
| Rootbit compact with byte stores | 7,272 | 5,422 | 12,694 | 1,456 | 1,336 |
| Pinocchio opt-level 3 | 7,300 | 5,386 | 12,686 | 4,344 | 3,560 |
| Pinocchio opt-level z | 9,094 | 6,638 | 15,732 | 4,336 | 3,528 |
| Pinocchio opt-level 3 with two account slots | 7,600 | 5,730 | 13,330 | 1,984 | 1,296 |

Sizes refer to the 4096-record initial policy only. The candidate ELF
SHA-256 for this row is `5be46a87b77a549895421ede700d0e39194a6523d14c8c2f380603b890735221`.
The candidate reduced CU on 40 observations and tied on 104 against the
same compiler with the option off. Against Pinocchio at level 3 it used less
on 60, the same on 17 and more on 67. The largest excess was 16 CU.

One state update costs 92 CU in the compact control and 68 with the
option. Pinocchio at level 3 uses 68 at capacity 4096 and 66 at capacity 2.
The corresponding level 3 sum is still 8 CU lower across this particular
distribution. The smaller two-slot Rust executable segment also matters
when comparing file sizes. See [the proof boundary](../../BYTE_STORES.md).
