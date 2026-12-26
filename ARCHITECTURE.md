# Rootbit v4 language charter and architecture review

Experimental decision record for experiment/v4-scale at 7c3317d. Audience is language designers, implementers and reviewers. The target is a Solana language in which developers can read account authority, arithmetic failure and external effects directly from the source. A migration succeeds when a developer can preserve an existing instruction contract with the frozen general compiler.

## Authority and scope

[AGENTS.md](AGENTS.md) governs work. [ROADMAP.md](ROADMAP.md) governs release order. [LANGUAGE.md](LANGUAGE.md) is an older guide headed 3.7. Examples here distinguish observed behavior from proposals. If guide, implementation and fixtures disagree, record the conflict and resolve it explicitly before depending on it. This review changes no release gate, syntax, binary or compiler.

| Evidence | Meaning |
|---|---|
| [rootbit-tools v4.0.0](https://github.com/SrMessiSOL/rootbit-tools/tree/bb2e5df926331fbe92cfceb0b6a5cce1630a37fd) | Tagged baseline and branch ancestor |
| [rootbit-tools main inspected](https://github.com/SrMessiSOL/rootbit-tools/compare/bb2e5df926331fbe92cfceb0b6a5cce1630a37fd...20ccc26835db8e7aab70d1988be633579abcb01f) | Two later commits changed ROADMAP, STATUS and the publication record only. C07 and C08 marked complete there. This branch still reports both pending. Preserve its evidence and reconcile documents before integration. |
| Local 7c3317d | 22 changed files under rb since the tag. Experimental capabilities below do not imply public support. |
| [rootbit-next snapshot](https://github.com/SrMessiSOL/rootbit/tree/d595204fc14059a4093ec24ca49fe78a91f67887/experiments) | Available Rust experiment in another repository. Only this snapshot was inspected. Unpublished v5 implementations and proofs remain unassessed. |

## Ten operating rules

1. Rootbit is the product. Measure what its users can express.
2. Every helper must name the language question it answers.
3. Specify outputs, failures, error order and observable effects first.
4. Write the smallest natural Rootbit example before changing implementation.
5. Compile and replay it on the pinned existing version.
6. Preserve the first failure and seek a general rule.
7. Exercise the rule in an independent second application.
8. If it fails, revise the rule and replay prior cases.
9. Exclude program names, hashes, layout fingerprints and fixture-specific rewrites from optimization decisions.
10. Protect existing behavior, size and costs with regressions.

## How the implementation works today

[ir.encode](rb/ir.py) runs numeric, frontend and wide lowering before packing statement records and expression trees. [Block expansion](rb/blocks.py) already substitutes calls and handles scoped borrows before scalar typing. [Composition](rb/composition.py) and [numeric lowering](rb/numeric.py) expand values into operations and generated names. Integer field layouts are carried separately in metadata. [Program](rb/language.py) and [Compiler](rb/compiler.py) consume physical records for direct sBPF generation. [Verification](rb/verify.py) has a separate path model. A successful build alone establishes neither proof coverage nor ABI compatibility.

This layering makes a source type hard to recover after expansion. A generated marker selects checked behavior. A group count needed special tracking after local renaming. These are concrete reasons to preserve semantic facts through transformations. They do not justify a second compiler.

## Decisions and counterarguments

| Area | Keep and reuse | Change proposed and test that could reverse it |
|---|---|---|
| Execution and diagnostics | Ordered checks and transaction-level effects. Preserve first failure, account bytes, owners, balances and inner calls. | Classify failure before mutation, failure after CPI and runtime rollback separately. If two failing checks reorder, reject the transformation even when both paths revert. Fee payer costs remain observable. |
| Numeric types | Checked signed and unsigned 8 through 128 bits, explicit casts and little-endian layouts. Keep wider arithmetic experimental. | Specify exact intermediate widths, signed division toward zero, dividend-signed remainder, zero divisor, MIN divided or reduced by ÃƒÂ¢Ã‹â€ Ã¢â‚¬â„¢1 and cast rejection. Preserve intermediate overflow in ordinary expressions. Compare exact ratios against explicit widening before stabilizing a four-argument overload. A rounded intermediate cannot be silently fused. |
| Aggregates and memory | Nested records, bounded arrays and views in [collections](rb/collections.py). Existing scoped borrow checks are useful. | Track account identity, byte interval, access and lifetime. Allow simultaneous reads and provably disjoint writes. Reject uncertain mutable overlap or insert a documented runtime check. Invalidate stale views across resize, close and potentially mutating CPI. Reject escaped local references. Reconsider full lifetime syntax unless scoped rules fail two independent examples. |
| Functions and control flow | Keep bounded native loops and the [u64 leaf ABI](rb/leaf.py) with one to four arguments. Expansion remains a reference. | Type a function once. Preserve parameter modes, result, error propagation and effects at every call. Start with an acyclic call graph. Compare expansion and calls for 1, 2, 4 and 8 uses. Keep expansion where calls only increase costs. Bound frame and call depth separately. |
| Accounts and CPI | Explicit roles, signers, PDA seeds, token interfaces and [bounded groups](rb/groups.py). Readonly describes required access, not an exclusive transaction flag. | Make each operation declare read, write and signer requirements independently. Track owner checks separately. Deriving an external address grants no signer right. Treat unknown effects conservatively. Keep bounded payment traversal distinct from arbitrary dynamic CPI. |
| IR and ABI | Preserve direct sBPF and retain the binary format as an interchange option while consumers depend on it. | One typed instruction description should drive validation, ABI, clients and proof inputs. Keep offsets, limbs, registers and stack slots in lowering. Test existing clients against byte fixtures before changing layout. Remove an intermediate serialization step only if consumers and repeatability survive. |
| Verification | Retain runtime guards and existing proof subsets. | Report proven, tested, unsupported or unknown per obligation and layer. Native loops currently cause verify.paths to reject. A source invariant needs initialization, preservation and exit checks. An ELF claim also needs correspondence with emitted instructions. Never infer either from a replay count. |
| Tooling and migration | Reuse existing LiteSVM replays, Rust host oracles and error fixtures. | Emit a source-span diagnostic with expected type and account role. Derive client fixtures from the same schema but validate against independent bytes. Keep comparison tooling subordinate to a concrete migration question. |

## What to transfer from v5

The snapshot's compiler/src/effects.rs represents branches, loops and calls and conservatively sequences effects through one state token. Adopt this ordering first. Split effects by account only after alias reasoning can justify it. Its lib.rs separates inputs, fields, regions, statements and postconditions. Carry those distinctions forward, keeping signer authority independent of physical offsets. Its types.rs stores named aggregates and functions but also string mappings. Reuse the concepts and tests without importing a second type authority.

The [earlier compatibility run](scale/README.md) translated four of sixteen unmodified programs in that snapshot. Three compiler unit tests passed again during this review. Neither metric evaluates the full private v5 work. A rewrite would need stronger migration coverage and a measured reduction in semantic duplication. Keep Rust as an independent oracle where available.

## First proposed vertical change

Behavior first. A helper computes a checked signed adjustment used by both a position ledger and an unrelated calibrated sensor. Evaluate arguments once in source order. The first failing conversion or addition rejects the instruction. No committed partial write. Two calls with unequal arguments must remain distinct.

Proposed source sketch only, pending a frozen syntax trial.

~~~text
fn adjust(value:i128, delta:i128) -> i128
    return value + delta
end
~~~

Start with the current expression syntax as control. A new spelling needs a demonstrated benefit. Preserve source span, parameter types, result, overflow mode and an ordered effect list on the checked call. Lower the same call through expansion and a physical ABI where supported. Compare both with Rust checked_add for zero, MIN, MAX, cancellation, first and last failure, repeated use and nested calls. A sensor must be authored independently of the ledger. Do not claim a second application for a renamed fixture.

A minimal typed record can coexist with the current emitter. Introduce it at one boundary only. Keep the old path as a differential control until outputs agree. If a second source of truth is required indefinitely, stop the transition and simplify the boundary. Delay global SSA conversion until joins, liveness or a specific optimization demonstrably require it.

## Checked analysis follow-up

[Source analysis](rb/semantics.py) now covers checked function declarations including unused bodies and produces a layout-free scalar entry model for the supported subset. [P0 evidence](scale/P0.md) describes the mixed path, stack measurements, rejected alternatives and remaining work. [Percolator](https://github.com/SrMessiSOL/percolator-rootbit/tree/develop) is an external language check. Nine selectors share a binary. Differential tests still find mismatches. The original review and intermediate milestones below are historical.

## Typed calls implementation update

[Typed calls](rb/typed_calls.py) provide one checked expression signature and argument order for scalar and wide expansion. The compiler resolves each call before binding its parameters. The model exposes receiver, declaration line, use line, expected argument types and result. See [tests](tests/test_ir70.py). This is a first slice. It does not model statement functions, effects or lifetimes and cannot yet replace the existing lowering pipeline. Original review observations below refer to the baseline.

## Compatibility finding and release criteria

The tag and branch use the same RB 06 01 magic. The branch extends HEADS, including native loops. The tagged reader accepted a shared control and rejected allocation, reserve and rates with invalid statement record. The current reader decoded all four. This shows a forward-read incompatibility. It does not show that old software silently misexecutes these records.

Propose a new format version for incompatible records, explicit unsupported-version diagnostics and a legacy reader. Keep old encoding for the shared subset where feasible. Version the source language, binary records, instruction wire ABI and deployed account layout independently. Test oldÃƒÂ¢Ã¢â‚¬Â Ã¢â‚¬â„¢old, oldÃƒÂ¢Ã¢â‚¬Â Ã¢â‚¬â„¢new, newÃƒÂ¢Ã¢â‚¬Â Ã¢â‚¬â„¢new and newÃƒÂ¢Ã¢â‚¬Â Ã¢â‚¬â„¢old. Include malformed, truncated and unknown tags, field metadata round trips and an existing deployed account fixture. The smoke check below only covers a control and three forward reads. A distinct header alone is insufficient to close compatibility.

[finance36](rb/finance36.py) and [finance39](rb/finance39.py) still contain hash-bound paths. Retain historical reproducibility in isolation. Exclude them from general performance evidence and require default builds and CI to demonstrate independence from those profiles before promotion.

## Measurement ledger

Local reruns on 7c3317d with existing dependencies. [Earlier failure log](scale/LANGUAGE_FIRST.md) records oracle construction and limits.

| Observation | What remains unknown |
|---|---|
| 67 paired Stateless Asks cases, ELF 38,896 vs original 108,952 bytes | Creator bounds, metadata inconsistencies, aliases and multi-error precedence. Smaller code may reflect missing checks. |
| 8 grouped disbursements and 268 ratio vectors passed | No proof for arbitrary group effects or all integer inputs. |
| 104 reserve and 142 rate cases matched Rust host methods | Normalized errors, no full Lending wire ABI, liquidation, accrual or CPI parity. |
| Reserve ELF 77,696 ÃƒÂ¢Ã¢â‚¬Â Ã¢â‚¬â„¢ 20,744 bytes, max observed CU 176,865 ÃƒÂ¢Ã¢â‚¬Â Ã¢â‚¬â„¢ 71,368. CU lower in 82, higher in 22. Prior recorded peak stack 1,080 ÃƒÂ¢Ã¢â‚¬Â Ã¢â‚¬â„¢ 1,064 bytes. | Two Rootbit implementations. Different minima and marginal stack gain preclude a blanket efficiency claim. Measure accepted and rejected paths separately. |
| Prior intermediate archive passed 132/133 unit tests. Windows denied symlink creation. | Full current clean suite remains required. Do not waive the missing test. |

[Loop measurements](scale/NATIVE_LOOPS.md) also show a size versus CU tradeoff. Report paired distributions per operation and input class, median, p95, maximum, sample count, ELF bytes, maximum frame and deepest call chain. Record build flags, runtime, source revision and oracle identity. Freeze the corpus before measuring. Require zero unexplained semantic differences and explicit review of every cost regression. A test count is not a language completion percentage.

## Ordered work and stop conditions

1. **Compatibility first.** Record the binary matrix, agree version policy, close same-header ambiguity and reproduce the full baseline in a symlink-capable environment. Reconcile release documentation with main separately. Maps to C08 compatibility evidence.
2. **Typed calls and memory.** Run the two-source experiment above, then add immutable and mutable record arguments and a CPI invalidation case. Require identical observable results, explicit unsupported diagnostics and bounded resources. If reuse is negligible, keep the simpler lowering.
3. **Effects and independent validation.** Finish the Asks gaps, separate external Token-2022 coverage from classic SPL, and run the original upstream program for every claimed path. Maps to C07 comparison evidence. Preserve unresolved cases.
4. **Resume Lending incrementally.** Pin the compiler before each new instruction family. Compare original wire bytes, exact errors, account deltas and ordered CPI on identical initial states. Stop at the first mismatch and generalize in a second program before expanding.
5. **Holdout.** Freeze a separate external program and acceptance cases before reading its implementation into the compiler design. No compiler edits during the first migration. Record unsupported constructs, hand-written adapters and developer effort. A successful holdout permits evaluation of Percolator, never an automatic migration claim.

These are proposed engineering dependencies, not changes to the release schedule. For each change record the expected behavior, natural source, frozen failure, alternative rejected, general rule, second program, regression delta and remaining uncertainty. A documented decision can be reversed when a counterexample invalidates it.

## Reproduction

Use the environment and pinned dependencies in [scale preparation](scale/README.md) and [Lending setup](scale/LANGUAGE_FIRST.md). The compatibility probe needs only Python, Git and the two Git objects listed below. It reads an archive in a temporary directory without checking out main. At 7c3317d strict mode failed. The [version policy](VERSIONING.md) records the correction and current matrix. Both the baseline and 2d7ae22 Git objects are required.

~~~text
python -I tools/roadmap.py
python scale/check_ir_compat.py
python scale/check_ir_compat.py --strict
python scale/check_groups.py ../port-out
python scale/check_asks.py ../port-out
python scale/check_allocation.py ../compare ../port-out
python scale/check_reserve.py ../compare ../port-out
python scale/check_rates.py ../compare ../port-out
cargo test --locked --offline --manifest-path ../scale-next/experiments/compiler/Cargo.toml
~~~
