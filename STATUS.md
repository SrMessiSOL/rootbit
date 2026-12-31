# Rootbit 4.1 release candidate 1

**Experimental checkout.** Start with the [revision map](CONSOLIDATION.md)
and [first program](README.md#run-the-counter-from-the-experimental-checkout).
The RC1 version string is shared by multiple trees. This page records the
history of that source candidate and its experiments. Use the build manifest
and exact commit to associate an ELF with any particular result.

Rootbit is a Solana language. Its job is to let a developer describe account constraints, arithmetic, state transitions and calls in source, and to give those statements predictable runtime behavior. The [working principles](AGENTS.md) apply to this branch, including independent checks of compiler behavior, comparable implementations and reproducible results.

The [integration guide](INTEGRATION.md) identifies the shared compiler,
the origin of the scalar and Foundation experiments and the CI evidence
required to compare revisions. This branch remains experimental.
The [consolidation review](CONSOLIDATION.md) records the outstanding
branch decisions and checks required before considering another candidate.

The [source candidate](RC1.md) reports 4.1.0-rc.1. It carries the reviewed development tree onto the SSH-signed snapshot based on edb5bdbec46167ffed0070bd94c6560a10797a40. The published compiler is 4.0.0 in rootbit-tools. No deployment or account migration is implied.

## What changed

* [Entry name checks](scale/survey/ENTRY_NAMES.md) compare generated
  programs with an independent integer model across two compiler profiles.
  They test whether a local declaration retains its meaning after a rename.
  Coverage is limited to the documented expressions and account layout.

* [Scalar path bounds](scale/PATH_BOUNDS.md) and [PDA frame addresses](scale/PDA_ADDRESSES.md) remain experimental. Independent model results and the historical finance sample are separate controls.

* [Compact ratios](scale/COMPACT_RATIOS.md) measures a general low-word optimization on the financial control, independent models and linked programs. It remains opt-in.

* [Promise driven development](scale/PROMISES.md) separates admission, availability and effects. The experimental `certify` command checks full declarations or explicitly conditional effects against one fixed-account ELF. [Human review size and coverage](scale/matrix/PROMISES.md) distinguish measured programs from companions. [Trade promises](scale/matrix/LEAN_PROMISES.md) keep a mathematical balance model separate from the observed behavior of the pinned Core programs.

* The candidate wheel, zipapp and source command check the same [declared effects](scale/EFFECTS_CLI.md), including mixed fixed fields and record views. The [five-selector ledger](scale/matrix/COMPOSED.md) checks the exact ELF used in signed transactions. These local checks do not prove general CPI behavior.

* Optional [wide arithmetic](scale/WIDE_RATIO.md) and [bounded clears](scale/TAIL_ZERO.md) are measured separately across the [linked profiles](scale/matrix/LINKED_PROFILES.md) and 49 local programs. Extra [trading histories](scale/matrix/LEAN_TRADING.md) document the third-market limit. [InitDex](scale/matrix/LEAN_INIT.md) is a reference-only acceptance suite. The pinned score and supported selectors stay unchanged.

* The [effects command](scale/EFFECTS_CLI.md) checks an explicit contract for each linked selector. Fixed retirement distinguishes [public refunds](scale/PUBLIC_REFUND.md) from a required beneficiary signature. Review policy and stored refund keys before enabling public initiation.

* [Loop exits](scale/PREFIX_LOOPS.md), [packed field loads](scale/PACKED_LOADS.md) and [selector order](scale/DISPATCH_ORDER.md) are opt-in. The [linked profiles](scale/matrix/LINKED_PROFILES.md) compare both closes in a single executable. The [lending companion](scale/matrix/LENDING.md) separates record capacity from transaction size.

* Optional [word proofs](scale/WORD_PROOFS.md) reuse a checked upper word inside unsigned products. The matrix isolates this policy on all 50 workloads. [BurnChecked](scale/matrix/BURN.md) adds a separate three-account comparison against SPL.

* [Workload 50](scale/matrix/README.md) measures the partial Percolator Lean Core port. The repeatable replay excludes 39 known differences from the CU comparison. A separate [owner-first](scale/ACCOUNT_PRECEDENCE.md) build matches 22 more errors at extra cost. Additional linked images exercise [selector 19](scale/matrix/LEAN_CLOSE.md) and [selector 26](scale/matrix/LEAN_MARKET.md) with [header guards](scale/HEADER_GUARDS.md) and a [local proof of the closing writes](scale/CLOSE_EFFECTS.md). Frozen Rust V16 contributes neither costs nor coverage to the 50. The compiler defaults and pinned application sources are unchanged.

* [Native return ranges](scale/NATIVE_WORDS.md) specialize checked division inside loops. A [governance lifecycle](scale/matrix/GOVERNANCE.md) tests whole-record preservation through voting, finalization and rollback.

* [Independent scalar profiles](scale/SCALAR_PROFILES.md) separate direct comparisons, checked signed words and literal reuse. Shared procedures are selected before compacting their callers. The matrix tests the three options on local fixtures and Lean Core. Separate experiments cover two six-route staking layouts and the frozen V16 control. The release defaults stay unchanged.

* The optional [compact account scan](scale/COMPACT_SCAN.md) saves two CU per full ABI account in decode-first dispatch. The [matrix](scale/matrix/README.md) checks this separately on the pinned Lean Core subset, packed transfers and fees, and 32 TransferChecked cases against classic SPL Token. A separate diagnostic isolates the existing compact predicate lowering on 49 local programs. The release defaults and the 39 known Lean differences are unchanged.

* [Consecutive fixed writes](scale/CONSECUTIVE_STORES.md) reuse proven private offsets across checked account stores. The [matrix](scale/matrix/README.md) distinguishes test coverage from protocol coverage. It adds separate signed replays for packed transfers and fees and four-account TransferChecked against SPL Token.

* [Fixed record assignments](scale/FIXED_RECORD_FRAMES.md) extend the offline verifier to member updates in fixed opaque fields. The default build remains unchanged. [Store bounds](scale/STORE_BOUNDS.md) optionally remove a repeated window check after register allocation and validate the remaining instructions in the linked image.

* [Checked CLI builds](scale/CHECKED_CLI.md) expose the optimized single-entry API profile through `--optimize-checked`. The default build stays unchanged.

* [Fixed precision powers](scale/FIXED_POWERS.md) use inductive loop bounds for floor-rounded products. The signed grid varies catalog size, writable accounts, adjustments, selectors and exponent length. The paired finance report also tracks the power schedule on its own.
* [Large fixed records](scale/LARGE_RECORDS.md) can end in an opaque region beyond a short displacement. Linked checks cover high offsets and optionally fixed word stores. [Dispatch](scale/DISPATCH_ENVELOPE.md) supports a minimum input size per exact arity.
* [Nested sharing](scale/NESTED_CALLS.md) can extract one common suffix across helpers on request. The zero-increase CU policy leaves both measured examples inline.

* [Selected indices](scale/SELECTED_INDICES.md) carry the bound from a validated slot or remainder to its linked field reads. Two independent scaling tests cover 2 to 64 records, one to eight writable jobs and rollback across instructions.
* [Paired ratios](scale/PAIRED_RATIOS.md) reuse checked unsigned quotients. [Shared calls](scale/SHARED_CALLS.md) support shifted frames and indirect account bases. [Zero public keys](scale/ZERO_KEY.md) clear a fixed key field without borrowing a blank account.

* [Record bounds](scale/RECORD_BOUNDS.md) remove repeated scalar checks inside fixed loops and reuse immutable account searches. [Ordered owned groups](scale/OWNED_GROUPS.md) validate a bounded list of records in traversal order and permit subsequent passes to reuse the metadata.
* [Wide division](scale/LIMB_DIVISION.md) reduces code and compute for checked unsigned quotients and remainders. [Shared numeric reads](scale/SHARED_NUMERIC.md) extend the linked checker to callers of a restricted leaf helper.

* [Account lookup](scale/ACCOUNT_LOOKUP.md) selects a scoped record by full key. The [numeric checker](scale/NUMERIC_BOUNDS.md) validates recognized u8 and u64 array operations in linked images. Each checker documents the boundary of its proof.
* [Word ratios](scale/WORD_RATIOS.md) reduce checked wide arithmetic costs in the typed range profile. [Measured layout selection](scale/LAYOUT_CHOICE.md) compares inline and shared images with a per-case compute budget.

* The [key bounds checker](scale/KEY_BOUNDS.md) checks recognized fixed key accesses and loops in standalone images. [Word logs](scale/WORD_LOGS.md) add a terminal effect for checked entries. [Devnet receipts](scale/collections/DEVNET.md) compare two fresh pools per implementation.
* [Spill lifetimes](scale/CHECKED_SPILLS.md) and immutable carry facts reduce word traffic in checked arithmetic. [Shared regions](scale/CALL_STATUS.md) skip the return-status check only when the outlined region has no error edge. A one-trip native loop keeps its entry guards and drops the latch.

* [Fixed public-key arrays](scale/KEY_ARRAYS.md) support bounded runtime selection and key copies. The [staking benchmark](scale/collections/README.md) compares the expanded and native programs with a separate Pinocchio build in signed Token-2022 tests.
* [Scalar comparisons](scale/SCALAR_COMPARISONS.md) remove private order flags for direct word guards under typed ranges. The dispatcher supports a separate status for excess accounts when exact counts are required.

* [Checked wide arithmetic](scale/CHECKED_WIDE.md) specializes products, quotients and narrowing conversions under typed ranges. [Native wide facts](scale/WIDE_NATIVE_FACTS.md) let proven nonnegative functions use a one-word body. The [independent build lane](scale/matrix/PEERS.md) checks five other implementations against the same financial corpus.

* [Native call ranges](scale/NATIVE_FACTS.md) and branch joins carry proofs between checked scalar expressions. Small total functions can be inlined, while shared bodies keep the bounds required by all callers. Private spill reuse requires register allocation and typed ranges together.

* [Typed ranges](scale/TYPED_RANGES.md) can reuse facts about immutable values in checked programs. The [program matrix](scale/matrix/README.md) measures both profiles across 50 workloads and distinguishes live controls from historical comparisons.

* [Register lifetimes](scale/REGISTER_LIFETIMES.md) can remove dead frame stores and keep short-lived checked values in registers. Outlined calls preserve live results for each caller. An ELF profiler measures physical slots by region.

* [Counted messages and compact arithmetic](scale/COMPACT_FAMILIES.md) let a checked body handle several exact wire lengths and reduce wide arithmetic with literal divisors. Optional content matching finds common regions across nonadjacent handlers.

* [Repeated arithmetic](scale/REPEATED_REGIONS.md) can share checked code within a single handler on request, including signed and unsigned two-word calculations.
* [Dynamic account closure](scale/DYNAMIC_CLOSE.md) ties a terminal clear and lamport transfer to a stored public key. Linked machine checks cover this operation. Whole-program proof mode rejects it.

* [Verified outlining](scale/VERIFIED_OUTLINING.md) keeps dynamic stores and clears contiguous while sharing surrounding code. The linked verifier still rejects incomplete mappings.

* [Long dispatch](scale/LONG_DISPATCH.md) links checked handlers beyond the reach of a single branch and allows separate local application error mappings.

* [Exact instruction layouts](scale/WIRE_VARIANTS.md) can share a selector and account count when a link recipe opts into dispatch by message length.
  Checked entry expressions can also read signed Unix seconds from the Solana Clock with `clock_unix_timestamp()`.

* [Signed 128-bit record members](scale/SIGNED_RECORDS.md) use the same two's-complement representation as direct fields. Both fixed and runtime-sized regions support checked reads and writes. A sensor calibration program exercises signed endpoints, conversions, bounds and rollback.

* [Runtime account regions](scale/DYNAMIC_TAIL.md) let one program index packed records after a declared header. The [word checker](scale/WRITE_FRAMES.md) checks suffix stores and clears. Experimental [record checks](scale/RECORD_FRAMES.md) cover narrow and wide field writes. [Linked checks](scale/LINKED_FRAMES.md) repeat the local obligations on the final bundle. Whole-program contracts still reject these effects.

* [Checked integers](scale/INTEGERS.md), [collections](scale/COLLECTIONS.md), [records](scale/RECORD_VIEWS.md), [bounded loops](scale/WHILE.md), native calls and account data views extend v4. The [binary format](VERSIONING.md) distinguishes legacy encodings from new capability bits. The [source analysis](scale/P0.md) is still partial. A typed entry does not certify its emitted code. Some constructs retain legacy lowering.
* Bundle dispatch uses the tag and account count for variants. Decode errors precede account errors. Check actual branch and call displacements at link time. Reject unreachable targets. The [dispatch tests](scale/DISPATCH_ENVELOPE.md) use an unrelated repair shop. [Outlining tests](scale/OUTLINE_TESTS.md) also cover a large synthetic program. Program names, account layout constants and benchmark hashes do not select optimizations.
* Keep the base CLI and its examples. Exclude the experimental benchmark-specific pipelines. Preserve the legacy unchecked Token-2022 presence query on a one-byte TLV tail. The new compatibility reader rejects the truncated type. A first integration changed the fee example ELF. Fixing the reader rule restored the original digest without changing the fixtures. See [VM regression](tests/test_tlv_compat.py).
* The old array rejection at 65 elements conflicted with the new bounded range. Check the new endpoints and reject 65,536. No inference about transaction budget follows from a valid array declaration.

## Reproduce from this repository

Use a clean checkout, Python 3.13, Node, solders 0.29.0 and z3-solver 4.13.4.0. Run in the repository root with the same interpreter for each command. Missing optional modules can skip tests. Verify the final count and skips.

~~~sh
python -m pip install solders==0.29.0 z3-solver==4.13.4.0
python -B tools/bootstrap.py
python -B -m unittest discover -s tests -v
python -I -B scale/check_analysis.py
python -I -B scale/second_frozen/test_assignment.py
python -B -c "import hashlib,pathlib; rows=[r.split() for r in pathlib.Path('tests/fixtures.sha256').read_text().splitlines() if r]; bad=[p for h,p in rows if hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()!=h]; print(len(rows),bad); raise SystemExit(bool(bad))"
~~~

Local Windows run before publication: 343 unit tests passed, 53 binary fixture hashes matched. Source inventory compiled 41 examples, with 36 typed entries and 5 legacy entries. These measurements describe this corpus. They are not a completeness estimate. Historical reports in scale/ and reports/ retain their original experimental context. Some older experiments require archives, upstream builds or Git objects from rootbit-tools. Their results are not re-certified here. Start with the commands above.

## External test and next decision

The [separate Percolator experiment](https://github.com/SrMessiSOL/percolator-rootbit/tree/develop) maintains the frozen Rust V16 benchmark and the Lean Core port. Its pinned tests provide independent references for the Rootbit matrix. The reports separate selector support, matching transactions and known differences. Avoid production use, automatic migration claims and cross-language performance rankings. The compiler should change only when a second independent case supports the same rule.

The [candidate review](RC1.md) specifies known differences, mixed paths, independent checks and release boundaries. Check the exact PR revision, signatures and CI before integration. A source merge grants no deployment approval.
