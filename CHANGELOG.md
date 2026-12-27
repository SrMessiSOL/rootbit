# Release history

## 4.1.0-rc.1

- Compile checked integers, bounded loops, dynamic records and native calls. The [format contract](VERSIONING.md) specifies reader requirements for RB 7.0 and 7.1.
- Expose `--optimize-checked` for single-entry builds. Compare both profiles with a separate integer model and signed VM transactions.
- Validate supported memory operations on linked images. See [migration notes and limits](RC1.md) before testing the source candidate.
- Preserve pinned account addresses in client metadata. Decode fixed opaque fields in TypeScript and reject ABI 1 exports that cannot represent account roles.
- Run the 50-program matrix and isolated review on PRs to main. Rebuild the Playground archive and reference ELF with two Python versions before tagging.

## 3.5.0

- Add the opt-in `--range-opt --compact-errors` profile with live-range promotion, in-place wide division and inline fixed-point squaring.
- Validate IR acceptance and output fields for all 14 selectors of the [financial benchmark](compare/RANGE35.md) under the fixed account and arithmetic model. Add explicit error-order checks.
- Add accepted and rejected replay evidence, independent seed checks and the [verification guide](https://rootbit.org/verification/).
- Support nested multiline function calls and share the compiler version with the CLI and editor.

## 3.4.0

- Add arrays of records with literal indexing, default u64 arguments on multiline non-generic functions and field, index and arity diagnostics. [Runnable example](examples/v34/quotes.root)
- Add `--compact-errors --fused` with carry-aware products, quotient scaling, paired floor scheduling and allocation across branches.
- Extend linked equivalence to Leader Priority. Ten selectors have linked proofs and all fourteen have output checks under the owned-account model.
- Move the [benchmarks](https://rootbit.org/benchmarks.html) off the homepage. [Replay instructions](compare/FUSED34.md)

## 3.3.0

- Add `--compact-errors --compact-wide` to reuse registers and preserve the input pointer across wide arithmetic calls. Already normalized divisors skip the scaling ladder.
- Prove Compute Budget for a total of nine linked selectors. Check all fourteen for confined writes and stale output dependence.
- Refresh the dashboard and compiler playground. [Full replay](compare/COMPACT33.md) includes a separate [settlement submission contract](integrated/SETTLEMENT33.md).

## 3.2.0

- Add opt-in `--compact-errors --precision` for exact bounded products, fixed-point powers and register forwarding across frame restores.
- Recheck 14 selectors for stale outputs and write confinement. Prove linked equivalence on eight selectors under the documented ABI.
- Rerun 140,000 cases per full ELF and 370,000 signed settlements in separate LiteSVM studies. [Results and scope](compare/PRECISION.md).

## 3.1.0

- Add optional selective input loads, dispatch specialization, interval propagation and register reuse via `--compact-errors --tuned`.
- Skip identity multiplication during scaled powers. Verify the linked helper and add arithmetic checks for Compute Budget and Leader Priority.
- Ship [TypeScript adapters](sdk/README.md) and include the [full Crust submission](compare/TUNED.md) in the benchmark explorer.

## 3.0.0

- Add global register and frame reuse with specialized sBPF immediate instructions and range dispatch via `--compact-errors --global-alloc`.
- Add incremental verification and an explicit selection of operations for replay.
- Add local definition navigation and symbols to the language server and VS Code.
- Ship Solana library forms and [vault and escrow templates](examples/v30/README.md).
- [Replay the full suite and Crust](compare/GLOBAL.md) and ship the optimizer in the playground.

## 2.9.0

- Add opt-in cost-directed dispatch, selective output initialization and integer simplifications with `--compact-errors --adaptive`.
- Check the linked Receipt Claim block against the paired arithmetic rules.
- [Replay all 12 implementations](compare/ADAPTIVE.md) and ship the new compiler in the browser playground.

## 2.8.0

- Add opt-in paired ratio lowering for eligible terminal floor divisions. [Run Receipt Claim](https://rootbit.org/playground.html#claim).
- Replay all 12 implementations on shared cases with new seeds. Rootbit leads Claim, ties Vault and trails Crust on the other six shared operations.
- [Document](compare/PAIRED.md) the 1,000-byte code size increase, arithmetic checks and limits of equivalence coverage.

## 2.7.0

- Add numeric generic functions and exhaustive checked enum matching. [Run orders](https://rootbit.org/playground.html#orders).
- Enable editor diagnostics while typing and completions for nested fields and enum variants.
- Add opt-in live register allocation and a multi-account settlement checker for classic SPL transfers.
- [Compare all 12 implementations](compare/LIVE.md) on the shared eight operations. Crust leads seven and ties Vault at 50 CU. Rootbit leads the separate full suite.

## 2.6.0

- Add generic structs with one type parameter, nested fixed layouts and scalar pattern matching. [Run the order example](https://rootbit.org/playground.html#orders).
- Specialize bounded constant-divisor muldiv, skip groups of comparison branches and reuse the return register for zero stores. Optimized wide programs now use fast returns by default.
- Check the quotient decomposition with integer arithmetic and validate all 14 financial paths against the release ELF. Add invalid-selector simulations.
- Refresh the [full benchmark](compare/REPORT.md) and [separate Crust comparison](compare/community/RESULTS.md) with 10,000 cases per operation. The full ELF grew by 56 bytes. Rootbit won all 14 operations in the full suite. Crust won all eight shared operations.
- Refresh the compiler playground, guide and benchmark dashboard.

## 2.5.0

- Peel short terminal dispatch branches in optimized compact builds, eliminate redundant field initialization and reuse dead registers in checked subtraction chains.
- Add named integer ranges, checked conversions, range metadata and client checks. Add a [browser guide](https://rootbit.org/guide.html) and runnable fee example.
- Verify acceptance and successful state for compact portfolio and fee examples. Apply input bounds in the symbolic multiplication check.
- Integrate Sated as the eleventh financial implementation and refresh the paired samples. Vault Coverage falls from 68 to 53 CU. The compact financial binary grows by 32 bytes.

## 2.4.0

- Add named errors, checked enums, typed locals, bounded dynamic array access, multiline functions and aliased imports.
- Preserve source metadata in generated interfaces and add client validation. Step through local registers in the playground.
- Run the portfolio differential test with both compiler modes and test account aliasing. Refresh the financial and signed workloads. The compact financial ELF remains byte-identical to 2.3.0.

## 2.3.0

- Exit scaled powers early when the remaining positive power must be zero. Use `--no-short-power` for the control build.
- Link decoded arithmetic expressions to the integer checks and validate the 14-operation financial build.
- Publish 10,000 cases per operation, signed settlement measurements and a [community benchmark challenge](CHALLENGE.md).
- Compare local and LiteSVM account writes in the browser and complete input names and arithmetic routines in VS Code.

## 2.2.0

- Reuse register values and remove dead stack saves around local arithmetic calls in acyclic fixed-layout programs.
- Replay all 544,000 measurements. The financial ELF falls from 12,416 to 10,208 bytes and leads on mean CU for all 14 operations.
- Bind dispatch and helper checks to one financial ELF and IR with 68 additional arithmetic obligations.
- Measure successful fixed-account examples in a local LiteSVM WebAssembly worker.

## 2.1.0

- Schedule immediate expressions with fewer temporaries and load unpinned inputs from the fixed account layout. Prioritize leader priority in the finance program.
- Publish 544,000 LiteSVM measurements, including the 14-operation suite for ten implementations.
- Validate arithmetic helper transitions in the measured ELF against word-level specifications. Extend the arithmetic lemmas and add instruction mutation tests.
- Compile in a browser worker with a downloadable ELF, generated TypeScript, IDL, local instruction profile and static bounds.

## 2.0.0

- Compare ten financial and four validator operations on identical accepted inputs. Publish 432,000 LiteSVM observations across the main studies and controls.
- Verify dispatch paths against the measured ELF with explicit local helper assumptions.
- Generate TypeScript readers and embedded IDL. Filter local traces by case and line.
- Add continuous checks and an opt-in ten-implementation rebuild on GitHub Actions.

## 1.9.0

- Share checked wide multiply-divide routines and scaled exponentiation across calls. Fuse eligible narrow product quotients and account for internal calls in profiling.
- Add mathematical checks with `verify-wide` and differential tests for rounding, overflow and loops.
- Replay 424,000 LiteSVM observations with a rewritten wide finance module. Add signed DeFi stress fixtures and a separate liquidation study.
- Expose six studies on the [dashboard](https://srmessisol.github.io/rootbit/#full).

## 1.8.0

Added opt-in compact errors, shared scalar return paths, last-use register reuse and bounded u128 division. The [comparison](compare/README.md) includes both compiler settings and new wide financial inputs.

## 1.7.0

Added [checked u128 arithmetic](LANGUAGE.md#checked-wide-integers-17) to the Python compiler and [branch translation validation](verified/README.md#branch-translation-validation) for fixed scalar accounts. Inlining terminal returns lowered mean CU in the [ten-way comparison](compare/REPORT.md) while increasing mean ELF size.

## 1.6.0

Added unsigned 64-bit bitwise operations to the IR verifier, paired LiteSVM benchmarks for ten implementations and a signed-layout control. See the [method](compare/README.md) and [results](compare/REPORT.md).

## 1.5.0

Added typed Rust and TypeScript encoders, CLI templates, a local sBPF test runner, instruction tracing, dependency restore and digest checks, a Devnet simulation client and custom CPI interface verification. Expanded the paired study to 1,000 samples per action. See [developer guide](V15.md).


## 1.4.0

Check supported loader and PDA instruction sequences, extend binary validation to checked transfers, fee transfers, mint and burn, and add a randomized nine-way benchmark with a rational arithmetic oracle. The measured settlement binaries remain unchanged from 1.3.

## 1.3.0

Added [translation validation](verified/README.md), checked transfers, fee-aware token conservation and mint and burn models. Scheduled shared key checks and relative account reads, eliminated redundant spills and reused CPI descriptors. Rootbit averaged 2,954.75 CU in the [integrated suite](integrated/REPORT.md).

## 1.2.0

Added [SMT contracts](verified/README.md), counterexamples and binary hash comparison. Optimized redundant loads, arithmetic guards and CPI setup. [Nine-way rerun](integrated/REPORT.md) averaged 2,997.75 CU for Rootbit.

## 1.1.0

* Add checked ABI and JavaScript client generation, stdio LSP, VS Code completions and browser playgrounds.
* Add conservative compile-time input proofs and checked Token-2022 mint and burn operations.
* Schedule bounded multi-account expressions and reduce register spills in the C++ subset.
* Rerun the nine-way integrated suite.

# 1.0.0

* Compile paired classic SPL transfers with reusable instruction headers and metadata.
* Propagate immutable bounds through multi-account arithmetic and reuse guarded loads.
* Add modeled CU limits and a separate hook account resolver.
* Run 36 independent settlement programs and replay public SOL/USD snapshots locally.

# 1.0.0-rc1

* Reuse CPI frame pointers and expose Clock unix_timestamp.
* Add Pyth PriceUpdateV2 liquidation and read-only RPC inspection.
* Add nine-way PDA custody benchmarks with client composition and a shared on-chain adapter.

# 0.9.0-dev

* Reuse dead registers and eliminate redundant guarded subtraction checks.
* Add paired SPL transfers, clock checks, PDA settlement examples and liquidation fixtures.
* Add typed extension readers, checked fees, a package catalog and Linux compiler builds.
* Rerun nine implementations and expand differential testing to 512 inputs.

# 0.8.0-dev

* Added static structs, named enum constants, packed arrays and bounded source loops.
* Added account creation, initialization, closure, and checked transfers for classic SPL Token and Token-2022.
* Improved register use, expression scheduling and branch-local range analysis.
* Added local content-pinned dependencies, project commands, a Python zipapp and a VS Code extension.
* Added four signed DeFi ledger programs, atomic SPL settlement comparisons across nine toolchains, and seeded differential testing.
* Kept the earlier binary reader and appended a close statement opcode. Earlier compilers cannot compile the new close record.
