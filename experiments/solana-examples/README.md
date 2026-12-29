# Solana Foundation comparison

**Historical controls.** This directory preserves the experiments through
`dc3bf6d`. Its checked-in result files describe those builds. Use the
[shared compiler](../../INTEGRATION.md) and [current matrix](../../scale/foundation/README.md)
for new numbers. The topic inventory below and the executable inventory
in CI have different denominators. Never add their counts.

[Single-instruction results](SINGLE.md) cover ten one-instruction workflows, seven additional state or log comparisons and six narrower ABI or interoperability checks. The catalog has coverage of varying depth across all 55 topics.

[Basics results](BASICS.md) cover selected operations in all 14 Basics topics. [Tokens results](TOKENS.md) cover selected paths in nine more topics. [Token-2022 results](TOKEN22.md) cover nine additional topics. [Multi-CPI results](MULTI_CPI.md) revisit the mint and escrow paths and add selected operations in ten further topics, including all seven transfer hooks. See [the original six workloads](REPORT.md) for a narrower regression baseline. These are experimental local measurements. Remaining work includes the rest of the 55-topic catalog and broader ABI coverage.

The README links 73 implementation folders. Three additional Pinocchio implementations exist in the tracked manifests for cross-program invocation, repository layout and Token-2022 CPI guard. The full inventory has 76 implementation folders and 86 cdylib manifests. A manifest is not a successful build. All 39 Basics ELF files were compiled. No mainnet or devnet transactions are sent.

## Reproduce Basics

Use the environment below and run from this folder. The build step only writes to the configured scratch checkout, artifacts and Cargo directories. Limit compilation to the Basics prefix.

    python catalog.py
    python build.py basics/
    python basics.py

The last command executes 346 fixture runs. It requires the exact reference artifacts for the historical six-operation regression check. Use python basics.py --check-only to recheck existing results against the installed reference ELFs. The pinned revision plus a clean scratch checkout prevents unrelated local manifest changes. The scripts never request wallet credentials.

The cases in accounts.py cover system account creation, rent payouts, visits and favorites. toggle.py invokes Hand and Lever on isolated Solana VMs. log_cases.py checks the greeting and the height boundary. carnival.py generates ten Rootbit routes and compares individual application messages. growth.py checks that the original profile data survives reallocation, that only the rent shortfall changes hands and that malformed cases roll back.

## Original six workloads

| Topic | Expected behavior | Remaining limitations |
|---|---|---|
| Counter | A writable owned u64 goes from 41 to 42. Read-only state must stay unchanged. | Increment only. No initialization, formatted logs, unknown-tag or overflow equivalence. |
| Checking instruction accounts | Require signer, empty new account, funded program-owned account and system program. | Non-signer succeeds on native and funded new account succeeds on Anchor. Different constraints and logs. |
| Transferring SOL | One binary with two selectors. Move 12,345 lamports via System CPI or direct debit. Reject unsigned, read-only and insufficient transfers without moving funds. | No exhaustive alias, ownership or error-code parity claims. |
| Account data | Update a fixed 49-byte profile and preserve a 12-byte suffix. Reject wrong PDA, invalid length and unsigned updates. | Only the Pinocchio update operation. Creation and dynamic strings are missing. |
| Closing accounts | Refund the profile PDA and remove it. Reject unsigned and wrong-PDA closes. | One profile layout. Anchor and native use their own empty Borsh profile fixtures. Other layouts and reallocations are missing. |

These five topics have additional unmeasured paths. No mainnet, devnet, keys, fees, rent prediction or external review are involved. The profiles use different encodings. Program IDs are fixture IDs, not deployment targets.

## Reproduction

Use Python 3.13, solders 0.29.0, the dependencies of this checkout and Anza platform tools v1.59 on Windows. Run from this directory with Python assertions enabled. Point PYTHONPATH to the root of the compiler checkout. Set SOLANA_EXAMPLES to a clean disposable checkout of [program-examples](https://github.com/solana-foundation/program-examples/tree/dbda10716155e8a00ca2023d8660c32035bf17c4). Set PLATFORM_TOOLS to the directory containing rust and llvm. Use a writable CARGO_HOME and CARGO_TARGET_DIR with enough space. Do not run unrelated builds in the same target directory.

    python catalog.py
    python build.py basics/counter/ basics/transfer-sol/ basics/checking-accounts/ basics/account-lifecycle/
    python bench.py
    python report.py --strict
    python regress.py
    python close_diff.py

References are release builds for sbpfv3-solana-solana with llvm-objcopy --strip-all. Build one manifest at a time to avoid unifying std and no_std features. Cargo.lock comes from upstream except for missing workspace locks, resolved offline and saved here as *.Cargo.lock including cpi-native.Cargo.lock for the native Hand and Lever workspace. The build helper copies those into the disposable checkout if absent. It refuses conflicting local locks. The catalog records available frameworks, not build status. A missing artifact is never a zero CU row.

The report uses transaction CU in isolated LiteSVM instances with separate fee payers. Data, ownership, account ordering and selectors are adapted to each ABI. Success CU includes logging and CPIs. Binary sizes include all operations of each artifact. The Pinocchio lifecycle example has more handlers. Full raw logs, errors and ELF hashes are in results.json. Match means a fixture met the documented expectations for that implementation. Logs and exact error values may differ across frameworks. Use regress.py for same-implementation error, CU and size checks against baseline.json from compiler 49716e2324cba6de6d7d4d36b0e456d018923550. The original strict report checks 22 operation/framework pairs. Use basics.py for expanded coverage.

## Compiler experiments

A decode-first dispatch loop must consume each account once, including duplicate accounts, before interpreting the wire data. Move the nonzero test to the bottom after checking empty input. Both paths share the last eight bytes of the pointer advance. Subtracting eight before alignment preserves all length residues. For at most 255 accounts there are at most 254 taken back edges. This saves one instruction per account and eight bytes per linked program here. Never pick a dispatch policy based on the benchmark name. Retain decode-first because changing that policy can change rejection precedence.

Closing a fixed owned account must clear exactly the declared span. Emit naturally aligned 4-, 2- and 1-byte tail stores instead of a byte per trailing byte. No adjacent padding may change. The store-count test covers 23 sizes. close_diff.py compares a signed ticket and a PDA order to the base revision. The rows of close-results.json are PDA flag, rejection flag, old and new bytes, old and new CU. Seven remaining bytes cost three stores instead of seven. This change has no effect on one-byte tails. The fixture comparison is not a proof of general equivalence.
