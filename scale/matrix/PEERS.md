# Rebuild the finance peers

## Acceptance contract

Run the same checked Rootbit program and the complete Rust, Pinocchio, C,
Crust and handwritten sBPF assembly programs on 140,000 ordered successful
inputs. Each program must produce the six expected output words, preserve
the account owner, balance and executable flag, and perform no inner calls.
Do not score a missing or substituted executable. A reproduction requires
a matching input digest, a matching executable digest and size, and the
same CU at every archived position. The report gives both absolute costs
and matched comparisons against today's checked build.

These are arithmetic kernels with a single writable account. The corpus
excludes rejections, signature verification, CPI and settlement. Error
precedence and rollback need separate tests. Crust's pinned backend
recognizes a specific 14-operation finance profile. Its results here
cannot represent general Crust source. The assembly port shares Rootbit's
instruction encoder and specifies its own register and arithmetic logic.
Rust and Pinocchio use the same checked Rust math with different entry
points. Count them as distinct implementations of one language.

## Reproduce the five builds

Use a disposable Ubuntu 24.04 x86-64 runner with Docker, rustup, Git,
Python 3.13 and the pinned matrix dependencies. Generate the full CSV
as described in [EQUIVALENCE.md](EQUIVALENCE.md). From the checkout root,
choose a fresh output directory and run

```sh
bash scale/matrix/rebuild-peers.sh ../peer-build
python -B -m scale.matrix.peers --artifacts ../peer-build --vectors ../full.csv --out ../report
```

The runner needs network access for initial source and toolchain downloads.
The Crust compiler runs in a read-only, network-disabled container under
an unprivileged user. Its source tree is exported at
[af4cd41](https://github.com/Solizardking/Crust/tree/af4cd41c8e0a80fd7117f6406f98e1b9d31c183f).
The command invokes the same `compile_finance_full` backend as the
upstream CLI. The Python image digest is shared with the independent
compiler review. Store only the two reports as workflow artifacts.

The other ports reuse the [original generators](../../compare/ports).
The toolchain archive for [Anza v1.57](https://github.com/anza-xyz/platform-tools/releases/tag/v1.57)
is verified before extraction. Cargo fetches the [locked dependencies](../../bench/rust/Cargo.lock).
Build each Rust crate separately in offline release mode for
`sbpfv3-solana-solana`. The C code needs only the toolchain's standard
integer header, compiler builtins and C library. Both paths use the
bundled LLVM tools. No global Rust toolchain registration is changed.

The [original](../../compare/inputs.sha256) and [3.4](../../compare/fused34.sha256)
manifests identify the exact binaries and corpus. If a digest differs,
investigate that build before drawing conclusions. Missing binaries
cannot fall back to archived metrics in this job. The separate matrix
report continues to identify historical rows as historical. The peer
report records the live CU distributions, paired comparisons, hashes
and compiler versions in `peers.json` and a summary in `peers.md`.
