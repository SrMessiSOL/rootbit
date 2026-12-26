# Frozen v4 transfer test on a second protocol

C07/C08 local evidence. Target SPL Token Lending 0.2.0 ModifyReserveConfig (tag 14), selected because both reserve and market are independently packed, pre-existing accounts and this instruction mutates a non-word-aligned region while preserving all other bytes. The input is a complete 25-byte instruction. The ordered accounts are the writable 571-byte reserve, the 258-byte market and the current signing authority. Invalid config is checked first, then account ownership, market authority and signer, then reserve state and market association. Every rejected update must roll back. Compare errors, all account bytes, fees and absence of CPI. Prefer named packed fields and explicit conditions. Report unavoidable validation ordering differences and generated layout costs.

Frozen Rootbit commit 688a2f937f10b8b705950cc433ab763c04ada36e. SPL revision 264ca72de06b0c2b45c0b15d298000fe3f82db2e. The baseline extracts rb from Git in an isolated interpreter. The second replay deliberately loads the current working branch. Both replays use the same unmodified SPL Rust sources and locally built ELF.

## Method

Compile token-lending/program from solana-labs/solana-program-library at the pinned revision. The isolated manifest retains package metadata, production dependencies and crate types, omits workspace lints and dev-dependencies, and reuses scale/ports/locks/lending.lock. Build with Solana platform tools v1.52. No deployed artifact or network transaction is involved.

Tags 14 and 1 use the upstream instruction layouts, program ID and account order, including the market owner being writable on tag 14 and read-only on tag 1. For each pair the runner signs the same synthetic local transaction and compares the serialized message, every account object including lamports and owner, exact instruction error and absence of inner instructions. It also checks fee accounting and demands that successes change only the expected byte range. The tag 14 destination is reserve bytes 299 through 322 inclusive. The tag 1 destination is market bytes 2 through 33 inclusive.

Synthetic packed data includes randomized bytes outside the fields exercised. Configurations and new public keys use independent fixed seeds. Both modes replay the same tag 14 cases. The suite includes deterministic limits, bad account lengths, ownership, unsigned inputs, precedence of multiple errors, versions, malformed booleans, trailing input and read-only destinations. The original program executes in LiteSVM. No Rust handler was replaced by a Python prediction. CU ranges below count successful paired replays only.

## Historical observations through C11

| Variant | Tag | Pairs | Matching successes | Matching rejections | Different errors | Different outcome | Original CU | Rootbit CU |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Frozen | 14 | 93 | 66 | 20 | 5 | 2 | 1550 | 280-284 |
| Development bundle | 14 | 93 | 67 | 24 | 1 | 1 | 1550 | 309-313 |
| Development bundle | 1 | 73 | 65 | 7 | 1 | 0 | 894 | 117 |

The frozen tag 1 source failed at line 9 with unknown result type on direct assignment of a public key. The frozen tag 14 source compiled on its first attempt. The first isolated test ran before the upstream file existed. Waiting for linker completion resolved it. The upstream entrypoint emitted two unexpected cfg warnings for custom-heap and custom-panic. The original harness accidentally reused the existing config for the read-only failure. That exposed the no-op case and prompted separate tests with and without a change.

Five frozen tag 14 rejections differed on error identity. Two uninitialized accounts needed UninitializedAccount, two combined faults needed a later signer check, and the read-only write needed runtime read-only semantics. The two outcome differences were a read-only no-op and trailing instruction data. The original accepts both. Rootbit requires a writable destination and exact input length by default.

The second attempt moved the signature guard into the program to preserve source error order. This initially hit a mixed-lowering error on the packed field declaration. The branch now supports typed access to is_signer, direct assignment of pubkeys, an explicit mapping for UninitializedAccount and opt-in trailing input. Both ordered sources are bundled in one ELF. These changes address the order and trailing input cases, leaving three differences in 166 pairs. A read-only manager rotation and changed configuration return ReadonlyDataModified from SPL and custom error 4 from Rootbit. The unchanged read-only configuration succeeds on SPL and returns custom error 4 from Rootbit. Keep a strict default and explicitly design writable-destination semantics before changing the implementation. Suppressing those fixtures would hide a real difference.

This is partial instruction coverage. Two administration instructions do not establish parity for SPL lending, financial solvency, pending borrows, oracle handling or arbitrary account histories. Neither client ABI generation nor semantic preservation is proven by this test. The entire upstream ELF contains other handlers and logging. Its byte count cannot establish a binary-size advantage for a two-handler subset. Results depend on the chosen toolchain and inputs.

## C12 opt-in permission policy

[Read the updated contract and failure log](PERMISSIONS.md). With the new
account policy the original development cohort matches 166/166, including
the three cases above. The separate read-only variants match 164/164.
The 688a2f9 baseline stays frozen.

## Reproduction

Use the branch root and an offline Cargo cache containing the locked dependencies. The upstream checkout should use LF. The following PowerShell example expects platform tools v1.52 already installed. Keep the output directory outside the repository. cargo-build-sbf produces a local program keypair there as a side effect. This keypair is never required by either replay. The build uses no deployment command. The frozen replay exits 1 after printing the original differences. Both development runs should now exit 0. The separate address-book unit suite passed two tests covering four valid and ten invalid checked assignments on the development compiler.

```powershell
$src = "../solana-program-library-264ca72de06b0c2b45c0b15d298000fe3f82db2e/token-lending/program"
$out = "../port-out/second-frozen"
$env:RUSTC = rustup which --toolchain 1.89.0-sbpf-solana-v1.52 rustc
$env:Path = (Split-Path $env:RUSTC) + ";" + $env:Path
python -I scale/second_frozen/build.py $src $out
python -I scale/second_frozen/replay.py $out
python -I scale/second_frozen/replay.py $out --development
python -I scale/second_frozen/replay.py $out --development --readonly
python -I scale/second_frozen/test_assignment.py
```

Recorded on Windows with Python 3.13.9, solders 0.29.0. The upstream source hash covers sorted slash-normalized relative paths under src, a zero byte and each file's exact contents.

| Artifact | Bytes | SHA256 |
|---|---:|---|
| SPL source tree | | 00744d8d45c7ef69d9d1fddba0ddc30a0d1ca40006bf8e171f5d06e1bf5a610b |
| SPL release ELF | 285016 | 60cd59f1e8be07ab9e4f834c80539cdc197b96b9578a88ef9e6cc0c768868237 |
| Frozen tag 14 | 3184 | 79c8ab533574212c55f75cedd61e899383c130e5b298772c08dc58e13a36e2c4 |
| C11 development tags 14 and 1 | 4608 | addea04655f3c509f7124180ca3b6b688a9ff62501cbcbc4bf48e39179585483 |
| C12 development tags 14 and 1 | 4576 | 66b784e4093c714630c953801efc30f98909e88bee31edc81ac8d900d8264de6 |
