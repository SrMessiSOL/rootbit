# Acceptance criteria

Use unchanged SPL Token Swap handlers at 264ca72de06b0c2b45c0b15d298000fe3f82db2e. Compare initialization, both swap directions, fees, proportional and single asset liquidity, rejected instructions and account effects under the original ABI. Report unsupported combinations separately. Decompose CU on successful matched inputs without removing checks from distributed code.

## Scope and result

Manual experimental implementation of all six instruction families in the classic token subset, using the original account order and tags. The [reference](https://github.com/solana-labs/solana-program-library/tree/264ca72de06b0c2b45c0b15d298000fe3f82db2e/token-swap/program) is the original Rust processor built locally without changes to program or math source. The isolated workspace omits dev dependencies, uses a locked graph, release LTO, overflow checks, default features and Solana tools 1.52. This is not a verified deployment image. The offline locked rebuild matched SHA-256. Cargo warned about macro cfg flags. Both run with the same synthetic program address on separate local LiteSVM instances. No chain writes.

| Corpus | Compared pairs | Successful pairs |
|---|---:|---:|
| Sequential transactions | 60 | 38 |
| Development probes | 567 | 372 |
| Different seed, amounts and fees | 822 | 623 |
| Same held-out inputs with different reserves | 822 | 726 |
| Malformed requests | 13 | 0 |

2284 paired comparisons, 1759 successful and 525 rejected. Includes repeated inputs. Compared status, all 11 tracked pool/mint/user/token accounts and serialized inner instructions including account indices and payloads. Failed transitions also checked against their prestate. Payer fees, runtime log text, stack traces and all possible account privilege combinations are not covered. Single-step probes fork the same original initialized state. Only the first corpus advances both programs independently through a sequence.

The original ELF is 183416 bytes. Rootbit is 230880 bytes (+25.9%). The 38608-byte control from the previous experiment implements three instructions under a different ABI. Do not compare its size with the upstream full program. The largest immediate design issue is repeated code across arity variants and inline fixed-point functions. Share code in the compiler only after measuring the general case across another application.

Successful CU medians in the sequential corpus:

| Operation | n | Original Rust | Rootbit |
|---|---:|---:|---:|
| Initialize | 6 | 7870 | 3356.5 |
| Swap A to B | 6 | 16074.5 | 6765 |
| Swap B to A | 6 | 16547 | 6833 |
| Balanced deposit | 4 | 14656 | 6588.5 |
| Balanced withdrawal | 6 | 16164.5 | 7043.5 |
| Single deposit | 4 | 28554 | 6437.5 |
| Single withdrawal | 6 | 43805 | 7625 |

Each row mixes curve and fee configurations. Offset rejects deposits. Classic token program, synthetic mint decimals and one PDA configuration only. No full six-handler Anchor control. Use raw CSV rows by curve and owner fee, not medians as a public performance claim.

## Where the CU difference appears

Separate prefix-build experiment on the previous **three-handler control** with 1000 A input, no owner fee, 1976 B output, two classic transfers and one PDA. Each variant ends after a stage. Subtract cumulative CU in cu.csv. The first stage includes different work: Rootbit already validates packed headers, Rust returns after entrypoint deserialization and account-list matching. Rust and Anchor share the same arithmetic and SDK calls.

| Increment | Rootbit | Rust | Anchor |
|---|---:|---:|---:|
| Entry | 198 | 2072 | 2072 |
| Additional checks and PDA | 1721 | 2300 | 2420 |
| Arithmetic and output checks | 977 | 902 | 904 |
| Settlement including CPI preparation | 2200 | 3639 | 3629 |
| Total | 5096 | 8913 | 9025 |

Of 3817 CU difference vs Rust, 1874 appears at entry, 579 in remaining validation and 1439 in settlement, offset by 75 extra CU in arithmetic. Direct packed reads and stack-built descriptors are plausible explanations. Prefix recompilation affects dead code elimination and register allocation. These differences are not syscall timings or an attribution of every CU in the original program. Test-only prefixes must never be deployed. A fair follow-up should compare zero-copy Rust with the same validations and profile the full ABI over multiple addresses.

## Decision and failure log

- The original interface repeats an executable in shortened duplicate records. Explicitly repeated pinned callees now require the original index. Mutable data aliases remain rejected. Dispatcher walks short records and selects optional account variants by selector and arity. Ambiguous variants fail. No program hashes or benchmark-specific logic in code generation.
- Local block functions initially rejected bounded loops. Added lexical counters and matching scope checks. Typed conditions now support key comparisons. Token delegate and close authority tags are native u32 fields, not flattened user fields. The first attempt tried to load a nonexistent flattened limb.
- Host presence first failed account-count dispatch. First state-only replays also missed Transfer vs TransferChecked and unnecessary zero-value transfers. Changed to checked transfers with mint decimals, conditional fee legs, and compared inner instruction payloads. Classic SPL chaining is limited to operations preserving layout.
- The first 567-probe run had 32 mismatches in codes or CPI traces. Limit insufficient reserves before transfers, guard dual fees before subtraction and clamp negative withdrawal square-root bases to zero like SPL. Retest passed. A failed edit of the varied runner originally reran the previous seed. Discarded that run, updated reserves and matching mint supplies, and replayed.
- Nine of thirteen invalid inputs initially returned different statuses. Added explicit ABI error mappings including Custom(0), not success. Mapping is configured in source assembly, independent of optimizer selection. The invalid mint fixture supplies the wrong account layout. This does not prove equivalence for every invalid mint or error priority.
- The extended decimal model uses checked u128, 12 decimal places and a bounded 40-step Newton loop. Upstream uses wider intermediates and up to 100 steps. Extreme ratios, overflow boundaries, all fee-account exception cases, arbitrary extensions, delegated/multisig users, aliases allowed by SPL, trailing data, alternate token programs including Token-2022, production constraints and simultaneous errors are not established equivalent. No general source-to-ELF proof. These limits preclude a production compatibility claim.
- Existing Rate Limit and Timelock sequences, 384 dispatch cases, previous pool replay, packed comparison checks and five focused block tests passed. No new complete repository test run.

## Reproduction

Use tools and cached control inputs from LIFECYCLE.md. From repo root in PowerShell, with a clean output directory and network available for uncached crates:

```powershell
$pin='264ca72de06b0c2b45c0b15d298000fe3f82db2e'
curl.exe -fsSL "https://codeload.github.com/solana-labs/solana-program-library/tar.gz/$pin" -o ../original.tar.gz
tar -xzf ../original.tar.gz -C ..
python scale/prepare_original.py "../solana-program-library-$pin" ../spl-original
cargo +1.89.0-sbpf-solana-v1.52 build --manifest-path ../spl-original/Cargo.toml --locked --release --target sbpf-solana-solana -p spl-token-swap
New-Item -ItemType Directory -Force ../port-out
& "$HOME/.cache/solana/v1.52/platform-tools/llvm/bin/llvm-objcopy.exe" --strip-all ../spl-original/target/sbpf-solana-solana/release/spl_token_swap.so ../port-out/upstream.so
python scale/check_original.py ../port-out
python scale/invalid_cases.py ../port-out
python scale/extend_original.py ../port-out
python scale/extend_original.py ../port-out --holdout
python scale/extend_original.py ../port-out --varied
# Run build_live.py and run_pool.py as documented in LIFECYCLE.md before profiling.
python scale/build_probes.py ../port-out
python scale/measure_cu.py ../port-out
python scale/validate_original.py ../port-out
```

Stop on any failure. Use Python without -O. Evidence lives in evidence/original. The seven expanded .root sources are generated from abi.py, one per handler layout including the optional host. Never deploy the probes.
