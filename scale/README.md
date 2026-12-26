# Rootbit v4 scaling review

Historical baseline for experiment/v4-scale. See [current results and commands](../STATUS.md) for the integrated compiler and the separate protocol experiment.

Original scope of this review. No compiler changes, protocol-specific
optimization, deployment or on-chain transaction. The deliverable remains the
Rootbit language. The existing replay helper is test infrastructure.

## Behavior first

For each pair of implementations, require identical signed message bytes,
success vs rejection, and the expected account data on success or original
data on failure. Use a fresh LiteSVM for each run. Check owners and lamports
including the payer fee in the main corpus. For settlement require two inner
instructions on success and none on the minimum-output rejection. Compare
full classic SPL account records with independently calculated expected
balances. The recurrence and experimental compatibility probes only assert
status class and data. No claim about arbitrary account lists, complete error
priority, event compatibility, transaction sequences or production safety.

## Measurements

Each row below uses median ELF bytes **per program** and mean CU **per
successful input**. Each cell is bytes / CU. No costs for rejected inputs
are folded into the means.

| Existing workload | Programs | Success / rejection | v4 | Rust | Anchor |
|---|---:|---:|---:|---:|---:|
| One value, four operations per program | 8 | 224 / 224 | 728 / 44.9 | 1408 / 53.2 | 68748 / 1171.2 |
| Signed four-field financial state | 4 | 45 / 45 | 936 / 57.8 | 1596 / 66.4 | 69292 / 1312.0 |
| Seven accounts, PDA and two SPL transfers | 4 | 48 / 24 | 4396 / 2793.2 | 8200 / 4349.2 | 71668 / 7748.8 |

610 rows per implementation, 606 distinct program/input/prestate combinations.
Four negative inputs coincide after setting x to zero. The raw reports retain
multiplicity for traceability. All 1830 executions passed the specified
checks. Every one of the 293 rejection rows had a different numeric error in
v4. On the first two suites the codes were 13, 3 and 2 respectively. Settlement
returned 13, 8 and 8. A client depending on numeric errors needs an explicit
error contract. Preserving acceptance and state alone cannot establish ABI
compatibility. The input sets are internal, generated and correlated.
The integrated programs are short separate instructions, not entire protocols.

**Toolchain confound.** v4 emits sBPFv3. Rust and Anchor used the available
sbpf-solana-solana target (ELF flags 0), platform tools 1.52, opt-level 3,
fat LTO, overflow checks and one codegen unit. The installation lacks the
prebuilt v3 standard library. A separate build-std trial produced Rust and
Anchor v3 artifacts that LiteSVM rejected with "invalid file header". Do not
rank languages, quote rent savings, or combine these results with historical
v3 measurements. Repeat with matching supported v3 platform tools before
public performance claims. Rust uses the repository's low-level loader code.
Anchor 1.2.2 uses account validation with a custom entrypoint. Framework
overheads are specific to these templates. ELF length is not a SOL receipt.

## Controlled scaling and counterexample

Hold ABI, account, arithmetic, checks and inputs fixed. Repeatedly compute
floor((value * x + y) / z) with checked u64 intermediates. Compare to a Python
integer oracle. Test two valid inputs, zero divisor and multiplication overflow.
Below, CU is for initial 10000 and (101,13,100). All 92 executed checks passed
across the four implementations, including the additional Rust, Anchor and
experimental cases at 65. Each cell is bytes / CU.

| Iterations | v4 | Rust | Anchor | Experimental Rust compiler |
|---:|---:|---:|---:|---:|
| 1 | 584 / 44 | 1736 / 104 | 68720 / 1222 | 1416 / 169 |
| 4 | 936 / 88 | 2448 / 325 | 69384 / 1436 | 1416 / 370 |
| 16 | 2280 / 256 | 4560 / 1117 | 71608 / 2244 | 1416 / 1174 |
| 32 | 4072 / 480 | 1808 / 2407 | 68888 / 3503 | 1416 / 2246 |
| 64 | 7656 / 928 | 1808 / 4775 | 68888 / 5839 | 1416 / 4390 |
| 65 | rejected | 1808 / 4849 | 68888 / 5912 | 1416 / 4457 |

v4 expands the loop statically. It rejects 65 with "loop count must be 1..64".
The observed size ordering reverses between the 16 and 32 samples. This
does not identify an optimal threshold. Raising the parser limit would
amplify code growth. All 16 corpus and five accepted recurrence programs
produced identical ELFs under default and --no-specialize. No finance profile
was used. This check covers these inputs and this flag only.

## Selective reuse

The available rootbit-next snapshot is d595204fc14059a4093ec24ca49fe78a91f67887
from SrMessiSOL/rootbit experiments/solana-language. It is not evidence about
unpublished v5 work. Its three compiler unit tests and seven migration checks
passed. Unmodified arithmetic, flags, pricing and statistics compiled and
passed 224 replay checks. Allocation, ledger, order and risk report expected
closing parenthesis. All four signed state programs and four settlement
programs report "expected distinct mut owned account". These diagnostics
describe frontend incompatibility, not proof that the backend lacks the
operations. See compat.txt and compat.csv.

Reuse the loop semantics and control-flow tests from compiler/src/lib.rs
and compiler/src/sbpf.rs, particularly jumps, block parameters and dominance
checks. The contract path in src/effects.rs and sbpf/accounts/contract.rs
has distinct scope and limit checks. Do not transplant this parallel frontend
or assume it compiled the recurrence. The latter used the program path.

## Single next decision

Keep v4 source and direct backend. Define bounded counted loops with a
zero-based exclusive end, ordered checked operations, and rollback on error.
Start with the existing for syntax. Compare general unrolling against a
bounded back edge under identical semantics. Keep count and size limits
explicit. Never branch on a program name, binary hash, PC, fixture or the
sample sizes in this report. Do not add a separate product or compiler.

Before integration require all 16 existing programs to keep their v4
observable behavior including v4 error codes, the 65-iteration case to run,
and a second held-out body involving different data and control flow.
Measure bytes and CU independently. Reject a default switch that silently
regresses current supported programs. If a held-out case fails, record it,
revise the semantic rule or shared lowering and rerun the whole corpus.
If the general solution is not justified, keep the limitation documented.

## Reproduce locally

Start from this branch root at v4.0.0 (bb2e5df926331fbe92cfceb0b6a5cce1630a37fd)
plus scale/. Use a fresh output directory. Sibling ../compare is the
local SrMessiSOL/rootbit worktree 80333d1685449a56c0e81159550e44ff50b4bd6e
including the Compare replay helper. ../scale-next contains the experimental
snapshot above. These local dependencies are required, this is not a standalone
public kit. Use Python 3.13 with solders 0.29.0, Z3, native Rust edition 2024,
the 1.89.0-sbpf-solana-v1.52 toolchain and its llvm-objcopy. Populate Cargo's
cache with the two supplied locks before offline builds. On this Windows
host CARGO_HOME was ../anchor-counter-upstream/.cargo-home (absolute path).

    python scale/build.py ../compare ../out
    python scale/measure.py ../compare ../out
    python scale/integrated.py ../compare ../out
    python scale/loops.py ../compare ../out
    python scale/control.py ../compare ../out ../control
    cargo test --locked --offline --manifest-path ../scale-next/experiments/compiler/Cargo.toml
    cargo build --locked --offline --manifest-path ../scale-next/experiments/compiler/Cargo.toml
    python ../scale-next/experiments/migration/check.py
    python scale/loops.py ../compare ../out ../scale-next/experiments/compiler/target/debug/rootbit-next.exe
    python scale/compat.py ../compare ../out ../scale-next/experiments/compiler/target/debug/rootbit-next.exe
    python scale/check.py ../out

The CSV files under evidence/ contain per-input measurements and hashes.
Use the program path on your platform. Cargo paths may affect hashes.
