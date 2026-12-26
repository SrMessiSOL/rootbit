# Bounded collections and runtime ranges in v4

Branch experiment/v4-scale, starting at fcab5c9. The compiler and the language
are the deliverable. Existing sBPF, Compare, LiteSVM and the local Rust AST
inventory supplied the measurements. No network transaction or release.

## First define behavior

Portfolio sums a selected half-open interval of a signed, program-owned
account. Empty sums are zero. Indices must lie within the active positions.
Reject an invalid interval, too many positions or checked addition overflow
without committing any writes. Queue appends a value and removes a prefix by
copying the remainder left through an overlapping view. An error after append
must undo both the length change and the element write. The two programs use
different calculations, state changes and reference models.

The existing syntax already has array fields and half-open counted loops.
Extend it with an explicit length binding, slices, push and truncate. Use
the v4 physical ABI and bounded back edges, keeping the previous fixed array
path available. See [language rules](../LANGUAGE.md) and the five runnable
sources in this directory.

## Decisions and failure log

1. The initial three examples all failed with "unexpected done". The old
   unroller only recognized literal bounds. Runtime loops evaluate a scalar
   once, reject an over-limit count before the first iteration, skip zero and
   use the snapshot thereafter. This reuses the index slot and latch from
   native loops. The static cap remains in binary IR for nested cost analysis.
2. Old dynamic indexing expanded up to 64 scalar alternatives. Raising the
   limit alone would multiply code size. New indexed loads and stores verify
   a homogeneous contiguous span, check the active length and physical bound,
   and compute base + index * width. The account must be writable and owned
   for a store. An input span cannot be written. The existing packed scalar
   fields still determine physical offsets and client ABI. Compile time, RBB
   size and IDL size can grow with capacity even when ELF size is constant.
   The test suite checks equal ELF lengths at 4, 65, 128 and 256 slots.
3. Chose bounded inline storage with a fixed footprint and mutable length.
   Changing allocation size, variable-length wire messages and arbitrary
   Rust Vec<T> remain out of scope. 1024 elements is a compiler policy, subject
   to layout and transaction limits. An instruction with that many elements
   may not fit in a real transaction. The IDL records arrayLengths. Existing
   SDKs still see flattened physical fields. No automatic Anchor codec claim.
4. Slice endpoints are captured once. A slice shares storage and observes
   subsequent writes. Nested slices compose offsets. Truncating below the
   captured end makes subsequent use fail while that end is out of range.
   This is a checked view, not Rust borrow checking. Do not treat truncate as
   erasure. It preserves inactive bytes. Only root collections may resize.
5. Two initial negative tests unexpectedly accepted reads and writes using
   the generated physical name xs__3 or xs__1. Reserve the backing names in
   bounded-array source and rerun both checks. Keep the physical fields in
   the ABI. This source-level guard is not a verifier for untrusted binary IR.
6. Apply conservative lowering to indexed operations as well as loops.
   Do not infer cross-iteration facts, pointer independence or proof coverage.
   Formal verification requests fail closed for indexed operations and native
   loops. No CPI inside a loop. The implementation does not depend on a
   particular program name, instruction, benchmark, hash or code position.
7. Extend the cases to instruction data, byte elements and two accounts.
   All expected outputs are generated with independent integer/list operations
   outside the compiler. No conditional special cases were added to the
   compiler for these programs.

## Runtime results

Each case runs a fresh signed local LiteSVM transaction. Compare complete
data, owner and lamports for every application account, payer fee, exact
status and observed CU against the modeled upper bound. These cases have no
external calls. A rejection is only a pass when the expected error and
rollback match. Seed 4815. Counts include repeated boundary conditions.

| Source | Accepted | Expected rejection | ELF bytes | Max observed CU | Modeled upper |
|---|---:|---:|---:|---:|---:|
| [Portfolio](portfolio.root) | 31 | 39 | 1176 | 4305 | 4305 |
| [Queue](queue.root) | 63 | 7 | 1448 | 4002 | 4043 |
| [Credits](credits.root) | 67 | 3 | 808 | 3243 | 3243 |
| [Meter](meter.root) | 32 | 38 | 1600 | 13172 | 13172 |
| [Dispatch](dispatch.root) | 27 | 43 | 1192 | 1569 | 1569 |

The original v2.4 Portfolio example also passed its original fixture and
returned 42 in slot 2. Do not confuse it with the new window sum example.
The 16 historical programs matched all 1830 archived rows including hashes
and CU. All 132 prior loop cases matched. The toolchain limitations of the
original comparative report still apply.

## Reproduction

Use the local dependencies in [the baseline](README.md). The supplied
[results](evidence/collections.csv) contain one row per case. The scripts
derive expectations from the inputs. They do not consult this CSV.

    python -m unittest discover -s tests -p test_collections.py
    python scale/run_collections.py ../compare ../collection-reg
    python scale/native.py ../compare ../collection-reg
    python scale/regress.py ../compare ../scale-v0 ../collection-reg
    python rootbit.py test ../compare/examples/v24/portfolio.root ../compare/examples/v24/portfolio.json

## Percolator readiness

Use a named snapshot before comparing ports. The Cargo workspace in
[aeyakovenko/percolator-meta](https://github.com/aeyakovenko/percolator-meta/tree/d1a147cc36d3302fc2115d77a8adae7b4fa87241)
references a local path for percolator-prog. The matching commit exists in
[the public program](https://github.com/aeyakovenko/percolator-prog/blob/da64be639168b496833dd4c701607a94fcb06b6c/src/v16_program.rs).
That program pins [the engine](https://github.com/aeyakovenko/percolator/tree/143e68c4917ed0400a27b952f036a5677047cd84).
These are source revisions, without claims about mainnet deployment.

The existing syn visitor in ../port-inventory/src/main.rs found 50 Instruction
variants and matching patterns. [The inventory](evidence/percolator.csv)
records name, number of fields and distinct type names. The older local
inventory also had 50 rows. Only 49 names were shared and 39 shared entries
had different counts or type sets. The earlier inventory has no verified
revision in this run. The comparison cannot establish the direction or
history of an ABI change. Regenerate from the pinned program with

    cargo run --offline --locked --manifest-path ../port-inventory/Cargo.toml -- ../collection-percolator-prog/src/v16_program.rs

13 signatures have only u8/u64 or no fields. This says nothing about their
bodies. 25 include u16, 20 include i128 or u128, 3 include vectors of records.
Categories overlap. BatchTradeLeg needs a u16 asset index, i128 signed size
and two u64 fields. The engine uses views, mutable references, custom errors
and wide operations including U256 and I256. v4 has some u128 lowering.
It cannot yet express or translate that complete combination.

**Measured automatic parity at this revision: 0 of 50 demonstrated.** No
instruction was automatically translated and certified in this experiment.
Do not equate syntax coverage, AST counts or the 350 collection cases with
a percent of Percolator completed.

The next gate is to reuse the same checked indexing on records containing
mixed-width fields, and first specify conversions, overflow, division and
signed rounding. Validate two unrelated applications, including an external
one, before evaluating a held-out protocol. Require general functions and
mutable views, error and ABI preservation, bounded CPI and account effects,
then differential transaction sequences. For the final port require one
repeatable source translation with no hand-edited handlers, all variants
accounted for, actual typed input encoding, state, errors, logs, CPIs, size
and CU checks. Any unsupported construct must be reported. No Percolator
adapter or separate product is proposed.

## Validation log

All five programs emitted byte-identical ELFs from source, from RBB and
from source with --no-specialize. The 350 runtime checks comprised 220
successful transactions and 130 expected rejections. There were 14 collection
unit tests. In the LF checkout with test dependencies the full suite passed
120 of 121. The Windows host still denies creation of the symbolic link
required by test_style.Style.test_roundtrip (WinError 1314). This failure
also occurred before the collection changes. No test was disabled.
