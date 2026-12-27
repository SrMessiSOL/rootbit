# Comparing Solana program implementations

Which changes to Rootbit reduce executable size and transaction compute
without weakening the program's observable contract? Test the same source
with the change enabled and disabled first. A second implementation can
then show whether the remaining cost comes from arithmetic, dispatch,
account handling or the surrounding application.

The [catalog](languages.json) tracks 19 implementation paths. Twelve have a
shared historical arithmetic comparison. Nine also have signed settlement
measurements. Treat the catalog as a survey with explicit coverage. The
ecosystem has no fixed denominator here, and several entries share Rust.
A client SDK alone does not qualify as a way to write an on-chain program.

## Historical controls

These results belong to the [Rootbit 3.4 replay](../../compare/FUSED34.md).
The 50-program matrix has its own inputs, checks and compiler revision.
Never fill a missing matrix cell with an archived result. Links in the first
column describe the projects. The [build recipes](../../compare/README.md)
and [artifact hashes](../../compare/fused34.sha256) identify the actual builds.

| Implementation | Path to the measured program | Finance mean CU | Finance p95 CU | Signed mean CU |
|---|---|---:|---:|---:|
| [Rootbit](https://github.com/SrMessiSOL/rootbit) | Rootbit compiler, compact errors and fused arithmetic for finance, default for settlement | 147.563 | 391 | 3111.168 |
| [sBPF assembly](https://github.com/deanmlittle/hello-solana-asm) | Explicit registers and stack, [mechanically expanded expressions](../../compare/ports/assembly.py) for finance | 993.695 | 2722 | 3117.418 |
| [C](https://github.com/anza-xyz/cargo-build-sbf) | Clang and the [sBPF linker](../../compare/ports/clang.sh) | 749.876 | 2269 | 3431.656 |
| [Rust](https://github.com/anza-xyz/platform-tools) | Direct entry point with the Solana Rust and LLVM tools | 740.584 | 2273 | 5679.825 |
| [Pinocchio](https://github.com/anza-xyz/pinocchio) | Rust library for low-level account and instruction access | 776.296 | 2330 | 6065.075 |
| [Quasar](https://github.com/blueshift-gg/quasar) | Rust framework with program macros | 760.500 | 2289 | 3356.167 |
| [Anchor](https://github.com/solana-foundation/anchor) | Rust framework with derived account validation | 1946.409 | 3484 | 8527.075 |
| [TypeSOL](https://github.com/typesol/typesol) | TypeScript subset translated to C in this build | 846.924 | 2522 | 3850.171 |
| [Lean-SVM](https://github.com/aeyakovenko/lean-svm) | Lean 4 with a Solana backend | 423.450 | 937 | 5892.825 |
| [Rattle](https://github.com/Lean-Client/lean-rattle) | Pinned upstream Rattle program and experimental sBPF backend | 833.992 | 2285 | — |
| [Sated](https://github.com/TheTradoor/Sated/blob/6dd8765/docs/sbpf.md) | Checked source via freestanding C | 750.787 | 2293 | — |
| [Crust](https://github.com/Solizardking/Crust/tree/af4cd41c8e0a80fd7117f6406f98e1b9d31c183f) | Full 14-operation community submission, single ELF | 154.334 | 400 | — |

The [finance replay](../../compare/fused34-finance.json) weights 14 operations
equally with 10,000 accepted inputs each. LiteSVM checks six output words
per case. The harness excludes signature verification and token transfers.
The [signed replay](../../compare/signed34.json) weights swap, stake, repay
and fill equally with 10,000 successes each. It includes PDA checks and two
SPL Token CPIs. The aggregate excludes the Rootbit-only liquidation action.
Dashes mean the implementation did not enter that comparison. Rejections
have no weight in either CU column.

Both tables in the source data use `aggregate.metrics` keyed by
`archive_id`. Use the top-level aggregate for finance, since `prior_field`
omits Crust. Check the file and input digests in the catalog before comparing
numbers. Preserve full precision until presentation.

Three observations influence what to optimize next.

- **Arithmetic and accounting have different costs.** Rootbit and assembly
  differ by about 846 CU on average in finance and 6 CU in settlement.
  The second workload includes two token calls and different implementations
  of the surrounding logic. It cannot isolate arithmetic savings.
- **The mean can hide losses.** In the [paired results](../../compare/FUSED34_RESULTS.md),
  Crust consumed fewer CU on 28,123 finance inputs. It led the output-fee
  swap and add-liquidity operations by mean CU. Keep per-operation results
  alongside the aggregate.
- **Frameworks affect the comparison.** The [four Rust builds](../../compare/ports/rust.sh)
  use the same finance math with different entry points. Their measurements
  include dispatch, layout and validation. Some ports share generated formulas.
  Success on sampled inputs does not establish identical rejection behavior,
  independent business logic, deployment cost, throughput or latency.

## A size control for the range analysis

The [3.5 development replay](../../compare/RANGE35.md) re-ran both compiler
profiles on the same fresh inputs. The [raw data](../../compare/range35.json)
records ELF hashes, whole-file sizes and separate rejection measurements.
Keep this comparison separate from the 3.4 sample above.

| Profile on seed 350035 | ELF bytes | Mean CU | p95 CU | Maximum CU |
|---|---:|---:|---:|---:|
| Rootbit fused control | 8840 | 147.760 | 391 | 755 |
| Rootbit range | 8392 | 139.963 | 359 | 616 |
| Crust | 10184 | 154.547 | 400 | 819 |
| Rust | 14824 | 744.694 | 2274 | 14529 |

The range profile saved 448 bytes and about 7.8 CU per accepted input
relative to its control. That profile bundled multiple optimizations and
used a compact error ABI. It cannot attribute the difference to typed
ranges alone. The [current range contract](../TYPED_RANGES.md) requires
preserving operand evaluation and error order. Keep a guard if any path
lacks a valid proof at the point of use. Measure the linked binary again
after any change to that decision.

## Additional paths to evaluate

| Project | Specific prerequisite for a comparable port |
|---|---|
| [Zig](https://github.com/joncinque/solana-program-sdk-zig) | Pin the SDK and Zig compiler, then match the account layout and checked overflow behavior. |
| [C++](https://github.com/solana-labs/solana/blob/v1.18.26/sdk/sbf/c/sbf.mk) | Reproduce the historical Clang C++17 build and verify loader compatibility before scoring. |
| [Solang](https://github.com/hyperledger-solang/solang) | Compile Solidity for the Solana target and record any generated account or ABI overhead. |
| [Seahorse](https://github.com/solana-developers/seahorse) | Pin the Python subset translator, generated Anchor Rust and underlying Rust build. |
| [Steel](https://github.com/regolith-labs/steel) | Compare this Rust framework with the direct Rust entry point on the same program. |
| [Purp](https://github.com/DosukaSOL/purp-scl) | Preserve generated Anchor Rust alongside the input language and check the resulting ABI. |
| [SolanaPython](https://github.com/SolanaPython/SolanaPython) | Report the interpreter, payload, storage and invocation together. Separate shared host costs from incremental bytes. |

The project links establish candidate implementations. Buildability on the
current target, active maintenance and feature coverage need separate checks.

## Adding measured pairs to the 50 programs

1. Define the contract first. Pin program source, compiler and flags, VM
   features, input bytes, initial account state and expected outcomes.
   Choose a small arithmetic task, a stateful task and a separate multi-account
   task before extrapolating to a protocol. Reserve independent held-out cases.
2. Compare the exact instruction subset. Check success, errors and their
   order, account bytes, balances, signer and writable permissions, CPI
   behavior and rollback. Track compute exhaustion separately. Keep partial
   ports and incompatible ABIs visible with an explicit scope.
3. Record the linked ELF hash and bytes, load result, case counts, paired
   CU deltas, median, p95 and maximum by outcome. Report unsupported or
   failed cases alongside measured pairs. Never score a missing run as zero.
4. Publish the input and artifact identities with the commit. Split the
   report by workload and show how many comparable pairs contributed.
   Keep project-specific ports outside the optimizer. A generated port
   needs a separate oracle before it can serve as independent evidence.
