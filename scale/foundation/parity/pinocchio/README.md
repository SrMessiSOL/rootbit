# Pinocchio parity controls

Use the original program-examples libraries at dbda10716155e8a00ca2023d8660c32035bf17c4 for both builds.

The comparison covers distinct account roles, the one-byte unblock request and
a withdrawal with a one-byte tag followed by eight bytes of amount. It must
preserve the successful close and refund or transfer, rollback on failure,
the first error and its instruction, the fee and the CPI trace. Both images
of each peer share every other route, dependencies and build options.

For unblock, require an authorized writable signer, two writable owned
records of the defined lengths, the executable System program, canonical
config and wallet PDAs, discriminators, admin and a positive counter. On
success decrement the counter and refund the closed entry to that signer.

For withdrawing from two initialized buckets, require the admin signature,
writable owned vault, writable initialized SPL accounts and executable
classic token program. Verify the stored vault bump, associated source
account, record tag and version, administrator, token mints and source
authority before the amount and bucket kinds. Preserve refill, quota and
the original SPL transfer. Only the expected scopes and tested error
order on this finite input set can be compared. Do not infer general
program or language equivalence from a matching result.

## Rebuilding

Use a trusted checkout of
[program-examples](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4)
as EXAMPLES, the extracted [platform-tools v1.59](https://github.com/anza-xyz/platform-tools/releases/tag/v1.59)
directory as TOOLS and an empty directory outside Git as IMAGES. From the Rootbit
checkout with Python 3.13, set CARGO_HOME to a disposable registry cache. To
prepare a fresh cache while online, use the pinned checkout with the upstream
workspace lock. The optional first command downloads the target dependencies
of the workspace, including packages unrelated to these two programs. The
second command performs the actual comparison builds offline.

~~~sh
RUSTC="$TOOLS/rust/bin/rustc" "$TOOLS/rust/bin/cargo" fetch --locked --target sbpfv3-solana-solana --manifest-path "$EXAMPLES/Cargo.toml"
python -I -B scale/foundation/parity/pinocchio/build.py --source "$EXAMPLES" --tools "$TOOLS" --out "$IMAGES"
~~~

The build script exports only the two original Rust source trees and manifests
from the pinned Git object. It isolates one package per workspace, omits
dev-dependencies and preserves the crate types and release overflow policies.
The root lock supplies dependencies for both programs. The upstream block
list has its own workspace without a committed lock. Both variants use
Pinocchio 0.12.0, pinocchio-system 0.7.1 and solana-address 2.8.0.
Unblock additionally uses bytemuck 1.25.2 and pinocchio-log 0.5.1.
Rates uses pinocchio-associated-token-account 0.6.0 and pinocchio-token 0.8.0.
Cargo prunes irrelevant entries and the script checks the resulting digests
before compiling with the lock frozen.

| Lock | SHA-256 |
| --- | --- |
| Upstream root | 2265bf9422e1ee745a434d7c5f9ac17d6ba17c05a1644ad4413acb2eac0c5f7e |
| Unblock | 8fcc9e150c7526a3d96b4615da97f1ce8dedeb9a0fd921a43b357007e11e0701 |
| Rates | 6b02ebbe2d2f0530bd7ef6d82b9a472cfc9dfdb0789c06631a40663d8223e071 |

The Windows development run used rustc 1.95.0-dev (96d65bc22), Cargo 1.95.0
(bbbd3a760), LLVM 22.1.2-rust-dev, release mode, sbpfv3-solana-solana,
-Zremap-cwd-prefix= and llvm-objcopy --strip-all. The source digest in
manifest.json is SHA-256 of a compact, sorted JSON map from relative file
names to their SHA-256 digests, including the Rust modules, package and
workspace manifests, and reduced lock. It also records ELF bytes and hashes.
The target and toolchain differ from the existing upstream CI control. The
original block-list ELF here has 21,760 bytes, compared with 21,640 in that
control. Compare local builds to each other and retain both reports.

| Handler | Build | Bytes | ELF SHA-256 |
| --- | --- | ---: | --- |
| Unblock | Original | 21,760 | 3b224e4fb6e926355e48286a8d747d8f2e093b57752569c0caae9775c578a6d3 |
| Unblock | Matched | 23,016 | 1a4b425cfaac69135b1c28be15336d0e60436a6d74bddc6930ec054e6c0ea1f2 |
| Rates | Original | 19,568 | dc883a1203026dc8f121bb209f514a06ce60c5ab36e6dea233ebe1b3ee0e963d |
| Rates | Matched | 21,984 | 287eb7315366407778a844c2d8c635f2522bb3618697b9883fce32df6304fb47 |

The expected manifest SHA-256 is
fbecf8c180a49c1b8da8462b7d6ea40ecda7d88c2564f68ab4655d2b9191c12b.
An independent build can vary on different hosts. Investigate any differences
before using these numbers. See [the runner](../README.md) for signed replays.

## What the adaptation changes

The common code checks role aliasing, write access, executable IDs and
canonical addresses. Both programs validate instruction width before arity.
The matched unblock arm uses safe account borrows and close, one checked
counter decrement and one checked refund. It maps an empty instruction to
InvalidInstructionData. It still contains the upstream handlers for other
selectors. The matched withdrawal keeps the existing zero-copy vault cast,
refill calculation, quota checks, debits and signed transfer. It separates
the vault layout from header checks, evaluates both bucket costs before
refill, and reuses them. The source ATA uses a canonical derivation and
the vault uses the stored bump. The SPL helper checks size and owner and
the adapter additionally requires initialized, unfrozen state.

An earlier adapter validated the vault twice and tested the counter before
another checked decrement. This inflated both totals. The final builds
borrow the vault once, decode the amount once and check subtraction once.
Differences in dispatch, borrowing, arithmetic and code generation remain.
The cost change includes this refactoring and error ordering. Comparing
these implementations does not isolate a compiler optimization or imply
parity on arbitrary inputs.
